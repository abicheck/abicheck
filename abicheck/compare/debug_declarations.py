# SPDX-License-Identifier: Apache-2.0
"""Declarations that debug info shows and no export states, without headers.

* A member function or constant that the library does not export. GCC writes the
  result and the type of each; ``int g()`` and ``long g()`` have one symbol. A
  client compiles its own copy of an inline member, so an old program is safe
  and a source may not compile. Debug info does not say whether the member is
  inline or only declared, hence a risk.
* A C function that left the scope callers name it by. ``extern "C"`` keeps the
  symbol; ``n::f`` finds nothing. A using-declaration keeps the name.

Only a row both sides hold is compared. Clang writes the members its unit uses,
so a member absent from one side was not necessarily removed.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model import AbiSnapshot
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.resolved_type import (
    INLINE_NAMESPACE_SLOT,
    MEMBER_CONSTANT_SLOT,
    MEMBER_RESULT_SLOT,
    MEMBER_VALUE_SLOT,
    USING_SLOT,
    slot_key,
)

__all__ = ["DEBUG_DECLARATION_RULE", "diff_debug_declarations"]

#: Grades every finding of this module as a risk, with its reason.
DEBUG_DECLARATION_RULE = "declaration-by-debug-info"
UNEXPORTED_MEMBER_REASON = (
    "the library does not export the member; debug info does not say whether "
    "the header defines it for clients, nor the access of a constexpr constant"
)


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
            yield make_change(
                kind,
                symbol=symbol,
                name=symbol,
                description=f"{what} of an unexported member of {owner}: {was} -> {now}",
                old_value=was,
                new_value=now,
                effective_verdict=Verdict.COMPATIBLE_WITH_RISK,
                modulation_rule=DEBUG_DECLARATION_RULE,
                modulation_reason=UNEXPORTED_MEMBER_REASON,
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


def _left_scopes(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[Change]:
    then: Mapping[str, str] = old.resolved_slot_types or {}
    kept: Mapping[str, str] = new.resolved_slot_types or {}
    prefix = slot_key(USING_SLOT, "")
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
        if before == after or (before, symbol) in reexported:
            continue
        yield make_change(
            ChangeKind.DECLARATION_RENAMED,
            symbol=symbol,
            name=before,
            description=(
                f"C function {before} is now declared as {after}: the symbol is the "
                f"same, and debug info shows no declaration that keeps {before}"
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
