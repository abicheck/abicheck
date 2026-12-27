# SPDX-License-Identifier: Apache-2.0
"""Declarations that debug info shows and no export states, without headers.

* A member function or constant that the library does not export. GCC writes the
  result and the type of each; ``int g()`` and ``long g()`` have one symbol. A
  client compiles its own copy of an inline member, so an old program is safe
  and a source may not compile. Debug info does not say whether the member is
  inline or only declared, hence a risk. A virtual one that a header's class
  declares is different: the library calls a client's override of it, compiled
  with the old result, through the vtable. That is judged as with headers.
* A C function that left the scope callers name it by. ``extern "C"`` keeps the
  symbol; ``n::f`` finds nothing. A header's using-declaration, using-directive
  or namespace alias keeps the name.

Only a row both sides hold is compared. Clang writes the members its unit uses,
so a member absent from one side was not necessarily removed.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterator, Mapping

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.elf_facts import ElfMetadata
from ..model.resolved_type import (
    INLINE_NAMESPACE_SLOT,
    MEMBER_CONSTANT_SLOT,
    MEMBER_RESULT_SLOT,
    MEMBER_VALUE_SLOT,
    MEMBER_VIRTUAL_SLOT,
    NAMESPACE_LINK_SLOT,
    USING_SLOT,
    slot_key,
)
from .preserved_signature import swaps_word_and_pointer
from .same_representation_retype import qualifiers_differ_behind_pointer

__all__ = ["DEBUG_DECLARATION_RULE", "diff_debug_declarations"]

#: Grades every finding of this module as a risk, with its reason.
DEBUG_DECLARATION_RULE = "declaration-by-debug-info"
UNEXPORTED_MEMBER_REASON = (
    "the library does not export the member; debug info does not say whether "
    "the header defines it for clients, nor the access of a constexpr constant"
)
VIRTUAL_RESULT_REASON = (
    "an override compiled against the old header returns the same register, and "
    "its source no longer overrides the function"
)
_LONG_LONG = re.compile(r"\blong long\b")


def _virtual_result(was: str, now: str, elf: ElfMetadata | None) -> Verdict | None:
    """What a new result means to an override a client compiled, or ``None``
    where the kind's own verdict stands."""
    if qualifiers_differ_behind_pointer(was, now):
        return Verdict.API_BREAK
    if elf is None or elf.elf_class != 64:
        return None
    if swaps_word_and_pointer(was, now):
        return Verdict.API_BREAK
    if _LONG_LONG.sub("long", was) == _LONG_LONG.sub("long", now):
        return Verdict.API_BREAK  # both are 64 bits wide
    return None


def _exported(side: AbiSnapshot) -> set[str]:
    return side.function_map.keys() | side.variable_map.keys()


def _members(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    before, after = old.resolved_slot_types or {}, new.resolved_slot_types or {}
    retyped: set[str] = set()
    compared: set[str] | None = None
    for slot, kind, what in (
        (MEMBER_RESULT_SLOT, ChangeKind.FUNC_RETURN_CHANGED, "Return type changed"),
        (MEMBER_CONSTANT_SLOT, ChangeKind.VAR_TYPE_CHANGED, "Variable type changed"),
        (MEMBER_VALUE_SLOT, ChangeKind.VAR_VALUE_CHANGED, "Constant value changed"),
    ):
        prefix = slot_key(slot, "")
        for key, was in before.items():
            now = after.get(key)
            if now is None or now == was or not key.startswith(prefix):
                continue
            owner, _, symbol = key[len(prefix) :].partition("\t")
            if compared is None:
                compared = _exported(old) & _exported(new)
            if symbol in compared or symbol in retyped:
                continue  # by its own declaration, or already by its type
            retyped.add(symbol)
            verdict: Verdict | None = Verdict.COMPATIBLE_WITH_RISK
            reason, note = UNEXPORTED_MEMBER_REASON, "an unexported member"
            virtual = slot_key(MEMBER_VIRTUAL_SLOT, owner, symbol)
            if slot == MEMBER_RESULT_SLOT and virtual in before and virtual in after:
                verdict = _virtual_result(was, now, old.elf)
                reason, note = VIRTUAL_RESULT_REASON, "a virtual member"
            yield make_change(
                kind,
                symbol=symbol,
                name=symbol,
                description=f"{what} of {note} of {owner}: {was} -> {now}",
                old_value=was,
                new_value=now,
                effective_verdict=verdict,
                modulation_rule=None if verdict is None else DEBUG_DECLARATION_RULE,
                modulation_reason=None if verdict is None else reason,
            )


def _spelled(name: str, slots: Mapping[str, str]) -> str:
    """*name* as a caller writes it, without the inline namespaces it is in."""
    *scopes, leaf = name.split("::")
    kept = [
        scope
        for depth, scope in enumerate(scopes, 1)
        if slot_key(INLINE_NAMESPACE_SLOT, "::".join(scopes[:depth])) not in slots
    ]
    return "::".join([*kept, leaf])


def _namespace_links(slots: Mapping[str, str]) -> list[tuple[str, str]]:
    """``(scope, namespace)``, each as the prefix of a name in it."""
    prefix = slot_key(NAMESPACE_LINK_SLOT, "")
    found = []
    for key in slots:
        if key.startswith(prefix):
            scope, _, inside = key[len(prefix) :].partition("\t")
            outer = _spelled(f"{scope}::", slots) if scope else ""
            found.append((outer, _spelled(f"{inside}::", slots)))
    return found


def _finds(name: str, goals: Collection[str], links: list[tuple[str, str]]) -> bool:
    """Whether a lookup of *name* reaches one of *goals* through *links*, the
    namespace aliases and using-directives of the headers."""
    scopes = {text for link in links for text in link}
    scopes |= {goal[: goal.rfind("::") + 2] for goal in goals if "::" in goal}
    seen, pending = {name}, [name]
    while pending:
        text = pending.pop()
        if text in goals:
            return True
        for scope, inside in links:
            reached = inside + text.removeprefix(scope)
            if text.startswith(scope) and reached not in seen:
                seen.add(reached)
                # Only a name in a namespace known here leads anywhere.
                if reached[: reached.rfind("::") + 2] in scopes:
                    pending.append(reached)
    return False


def _left_scopes(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    then: Mapping[str, str] = old.resolved_slot_types or {}
    kept: Mapping[str, str] = new.resolved_slot_types or {}
    prefix = slot_key(USING_SLOT, "")
    links = _namespace_links(kept)
    reexported = {
        (_spelled(key[len(prefix) :], kept), target)
        for key, target in kept.items()
        if key.startswith(prefix)
    }
    functions = new.function_map
    for symbol, function in old.function_map.items():
        now = functions.get(symbol)
        if (
            now is None
            or function.name == now.name
            or symbol.startswith("_Z")
            or "::" not in function.name + now.name
            or "?" in (function.return_type, now.return_type)
        ):
            continue
        before, after = _spelled(function.name, then), _spelled(now.name, kept)
        goals = {after, *(name for name, of in reexported if of == symbol)}
        if _finds(before, goals, links):
            continue
        yield make_change(
            ChangeKind.DECLARATION_RENAMED,
            symbol=symbol,
            name=before,
            description=(
                f"C function {before} is now declared as {after}: the symbol is the "
                f"same, and debug info shows no header declaration that keeps {before}"
            ),
            old_value=before,
            new_value=after,
            effective_verdict=Verdict.COMPATIBLE_WITH_RISK,
            modulation_rule=DEBUG_DECLARATION_RULE,
            modulation_reason=(
                "debug info does not say which declaration the headers give clients"
            ),
        )


@registry.detector("debug_declarations")
def diff_debug_declarations(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if old.from_headers or new.from_headers:
        return []  # the headers declare the members and the names
    if not old.resolved_slot_types or not new.resolved_slot_types:
        return []
    return [*_members(old, new), *_left_scopes(old, new)]
