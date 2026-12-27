# SPDX-License-Identifier: Apache-2.0
"""Type changes that only a rebuild can notice.

Two retypes leave every call and every stored value as it was:

* a function-pointer type whose parameters or result change only in what they
  promise about the pointee (``int (*)(char *)`` -> ``int (*)(const char *)``),
  or in ``noexcept``. The same registers carry the same values, but a client's
  callback of the old type no longer converts;
* a handle: a typedef of a type the old client saw only a declaration of, or of
  a pointer to one, that now names another type. The client holds an address
  and hands it back, but code that spelled the old tag no longer compiles.

Such a finding keeps its kind and its evidence, and is graded a source break.
So does every type written with a handle whose target was renamed: a frontend
that resolves the typedef spells ``void (*)(Dev *)`` with the tag.
It is never graded lower, and never when a fact is missing. A handle stays a
break while the new library still takes or returns the old type under its own
name: an old client would then pass it an object of the new one.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.fact import replace_with_fact_sync
from ..model.snapshot import AbiSnapshot
from ..model.type_contract_spelling import calls_alike, named_target, names_type

__all__ = ["HANDLE_RULE", "grade_source_only_retargets", "retargets_a_handle"]

CALLABLE_RULE = "callable_contract_unchanged"
HANDLE_RULE = "handle_target_never_complete"

_RETYPES = frozenset(
    {
        ChangeKind.TYPEDEF_BASE_CHANGED,
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
        ChangeKind.UNION_FIELD_TYPE_CHANGED,
        ChangeKind.VAR_TYPE_CHANGED,
        # ``char *`` converts to ``const char *``, but a function type naming
        # one never converts to a function type naming the other.
        ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED,
        ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED,
        ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED,
        ChangeKind.FUNC_RETURN_POINTEE_QUALIFIER_ADDED,
        ChangeKind.FUNC_RETURN_POINTEE_QUALIFIER_REMOVED,
        ChangeKind.FUNC_RETURN_POINTEE_QUALIFIER_CHANGED,
    }
)

#: These name a symbol, which C++ derives from the parameter types.
_SIGNATURES = _RETYPES - {
    ChangeKind.TYPEDEF_BASE_CHANGED,
    ChangeKind.TYPE_FIELD_TYPE_CHANGED,
    ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
    ChangeKind.UNION_FIELD_TYPE_CHANGED,
    ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED,
    ChangeKind.VAR_TYPE_CHANGED,
}


def _never_complete(snap: AbiSnapshot, name: str) -> bool:
    """Whether *snap* declares *name* as a record and never defines it."""
    found = [
        record
        for record in snap.declarations.types
        if name in (record.name, record.qualified_name)
    ]
    return bool(found) and all(record.is_opaque for record in found)


def _spelled_types(snap: AbiSnapshot, alias: str) -> Iterator[str]:
    declared = snap.declarations
    for function in declared.functions:
        yield function.return_type
        yield from (param.type for param in function.params)
    yield from (variable.type for variable in declared.variables)
    for record in declared.types:
        yield from (member.type for member in record.fields)
    yield from (t for name, t in declared.typedefs.items() if name != alias)


def retargets_a_handle(
    alias: str, before: str, after: str, old: AbiSnapshot, new: AbiSnapshot
) -> bool:
    """Whether typedef *alias* went from one type clients cannot look into to
    another, and the new library has no more use for the first."""
    was, now = named_target(before), named_target(after)
    if was is None or now is None:
        return False
    (old_name, old_pointer), (new_name, new_pointer) = was, now
    if old_name == new_name or old_pointer != new_pointer:
        return False
    if not _never_complete(old, old_name):
        return False
    if not _never_complete(new, new_name) and not (new_name == "void" and new_pointer):
        return False
    # In C the alias may share the tag's name; only the tag is meant here.
    return not any(
        names_type(spelling, old_name, tagged=old_name == alias)
        for spelling in _spelled_types(new, alias)
    )


def _handle_change(change: Change, old: AbiSnapshot, new: AbiSnapshot) -> bool:
    if change.kind is not ChangeKind.TYPEDEF_BASE_CHANGED:
        return False
    targets: tuple[Mapping[str, str], Mapping[str, str]] = (
        old.declarations.typedefs,
        new.declarations.typedefs,
    )
    before, after = (side.get(change.symbol) for side in targets)
    return (
        before is not None
        and after is not None
        and retargets_a_handle(change.symbol, before, after, old, new)
    )


def _renamed_tags(old: AbiSnapshot, new: AbiSnapshot) -> dict[str, str]:
    """Old tag -> new tag of each handle typedef that names another type."""
    renamed: dict[str, str] = {}
    now = new.declarations.typedefs
    for alias, before in old.declarations.typedefs.items():
        after = now.get(alias)
        if after is None or after == before:
            continue
        if retargets_a_handle(alias, before, after, old, new):
            was, is_ = named_target(before), named_target(after)
            if was is not None and is_ is not None:
                renamed[was[0]] = is_[0]
    return renamed


def _only_names_renamed(before: str, after: str, renamed: Mapping[str, str]) -> bool:
    """Whether *before* is *after* once each renamed tag has its new name."""
    if not renamed:
        return False
    tag = "|".join(map(re.escape, sorted(renamed, key=len, reverse=True)))
    swapped = re.sub(rf"(?<![\w:])(?:{tag})(?![\w:])", lambda m: renamed[m[0]], before)
    return swapped != before and swapped == after


def grade_source_only_retargets(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """Grade the two retypes of the module docstring as source breaks."""
    if not any(change.kind in _RETYPES for change in changes):
        return changes
    out: list[Change] = []
    symbols = {f.mangled for f in new.declarations.functions}
    renamed = _renamed_tags(old, new)
    for change in changes:
        before, after = change.old_value, change.new_value
        if (
            change.kind in _RETYPES
            and change.effective_verdict is None
            and isinstance(before, str)
            and isinstance(after, str)
            and (change.kind not in _SIGNATURES or change.symbol in symbols)
        ):
            rule = reason = None
            if calls_alike(before, after):
                rule = CALLABLE_RULE
                reason = "The function type changed only in qualifiers behind a pointer or in noexcept."
            elif _handle_change(change, old, new) or _only_names_renamed(
                before, after, renamed
            ):
                rule = HANDLE_RULE
                reason = (
                    "Clients never saw a definition of either type behind the typedef."
                )
            if rule is not None:
                change = replace_with_fact_sync(
                    change,
                    effective_verdict=Verdict.API_BREAK,
                    modulation_rule=rule,
                    modulation_reason=reason,
                )
        out.append(change)
    return out
