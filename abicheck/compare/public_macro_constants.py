# SPDX-License-Identifier: Apache-2.0
"""Compare the macros that two public header sets leave defined for a client.

Each macro is compared on its own. A difference is a change only when the
inventories show it, and only when the headers rather than the environment
explain it; :mod:`abicheck.policy.analysis_assurance` names the rest.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.public_macro_values import (
    DEPENDENCY_PREFIX,
    ENVIRONMENT_PREFIX,
    EXTERNAL_KEY,
    FORMAT_KEY,
    HEADER_KEY,
    HEADER_SEPARATOR,
    PRODUCER_KEY,
    SELF_VALUE,
    UNMODELLED_VALUE,
    differs_only_in_numbers,
    display_value,
    is_constant,
    is_function_like,
    is_integer_value,
    is_marker,
    is_text_value,
    macro_names,
    split_function,
)
from ..model.surface_facts import is_header_declared

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def incomparable_context(left: dict[str, str], right: dict[str, str]) -> list[str]:
    """The context keys that stop any comparison of two inventories."""
    differing = [
        key
        for key in (FORMAT_KEY, PRODUCER_KEY)
        if not left.get(key) or left[key] != right.get(key)
    ]
    # A header split or a new header keeps some listed name. Two sets with no
    # name in common need not describe the same interface.
    shared = {*left.get(HEADER_KEY, "").split(HEADER_SEPARATOR)} & {
        *right.get(HEADER_KEY, "").split(HEADER_SEPARATOR)
    }
    return differing if shared - {""} else [*differing, HEADER_KEY]


def _comparable(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str | None]:
    left, right = old.public_macro_constants, new.public_macro_constants
    if not left or not right or incomparable_context(left, right):
        return False, "requires comparable public macro inventories on both sides"
    return True, None


def environment_differs(name: str, left: dict[str, str], right: dict[str, str]) -> bool:
    """Whether *name* depends on an outside macro that differs between the
    runs. The headers do not own such a difference."""
    outside = {
        dependency
        for side in (left, right)
        for dependency in side.get(DEPENDENCY_PREFIX + name, "").split()
    }
    return any(
        left[key] != right[key]
        for key in (ENVIRONMENT_PREFIX + dependency for dependency in outside)
        if key in left and key in right
    )


class _Elsewhere:
    """The names a client can still use though no public header defines them."""

    def __init__(self, inventory: dict[str, str]) -> None:
        external = inventory.get(EXTERNAL_KEY, UNMODELLED_VALUE)
        self.unknown = external == UNMODELLED_VALUE
        self.names = frozenset(external.split())

    def __contains__(self, name: str) -> bool:
        return self.unknown or name in self.names


def declared_names(snapshot: AbiSnapshot) -> set[str]:
    """Names a client of the header writes, which a macro would replace.

    An enumerator is not one: :func:`selector_values` covers it."""
    d = snapshot.declarations
    names = {f.name for f in d.functions if is_header_declared(f)}
    names |= {v.name for v in d.variables if is_header_declared(v)}
    names.update((record.name for record in d.types), (enum.name for enum in d.enums))
    return {name for name in names.union(d.typedefs) if name.isidentifier()}


def selector_values(snapshot: AbiSnapshot) -> dict[str, str]:
    """What an unscoped C name reads as in a client: its enumeration constant,
    unless a macro replaces it. ``#define NAME NAME`` replaces nothing."""
    values = {
        member.name: str(member.value)
        for enum in snapshot.declarations.enums
        if enum.is_scoped is not True and "::" not in (enum.qualified_name or "")
        for member in enum.members
    }
    for name, value in (snapshot.public_macro_constants or {}).items():
        if name.isidentifier() and not (value == SELF_VALUE and name in values):
            values[name] = value
    return values


def _calls_still_fit(before: str, after: str) -> bool:
    """Whether every argument count the old function-like macro took still
    matches the new one."""
    old, new = split_function(before)[0], split_function(after)[0]
    fixed = len(new) - new[-1].endswith("...") if new else 0
    if new and new[-1].endswith("..."):
        return len(old) - (bool(old) and old[-1].endswith("...")) >= fixed
    return len(old) == len(new) and not (old and old[-1].endswith("..."))


def _positional(value: str) -> str:
    """The body with each parameter spelled by its position."""
    parameters, body = split_function(value)
    names = {name: f"@{at}" for at, name in enumerate(parameters)}
    return " ".join(names.get(token, token) for token in body.split(" "))


def macro_change(before: str, after: str) -> bool | None:
    """Whether clients read another value: ``None`` when it is not known.

    An attribute, or a body that calls a helper, can be written in another way
    without changing its meaning, so text alone is no proof."""
    if before == after:
        return False
    if is_marker(before) or is_marker(after):
        return None
    if is_constant(before) and is_constant(after):
        return True
    if is_function_like(before) and is_function_like(after):
        if not _calls_still_fit(before, after):
            return True
        left, right = _positional(before), _positional(after)
        return False if left == right else differs_only_in_numbers(left, right) or None
    if is_function_like(before) or is_function_like(after):
        # ``F(1)`` needs a parameter list, and a constant is used without one.
        return True if is_constant(before) or is_constant(after) else None
    if is_text_value(before) and is_text_value(after):
        return differs_only_in_numbers(before, after) or None
    return None


def _still_declared(name: str, before: str, declared: set[str]) -> bool:
    # A function or a type can take the place of a macro with no value. One
    # that had a value also worked in ``#if``, which no declaration does.
    return not is_constant(before) and name in declared


def unverified_macros(old: AbiSnapshot, new: AbiSnapshot) -> list[str]:
    """Macros of the old headers whose change, if any, was not established."""
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    declared, elsewhere = declared_names(new), _Elsewhere(right)
    out = []
    for name in macro_names(left):
        before, after = left[name], right.get(name)
        if before == UNMODELLED_VALUE:
            out.append(name)
        elif is_marker(before) or before == after:
            continue
        elif environment_differs(name, left, right):
            out.append(name)
        elif after is None:
            if name in elsewhere and not _still_declared(name, before, declared):
                out.append(name)
        elif macro_change(before, after) is None:
            out.append(name)
    return out


def _value_changed(name: str, before: str, after: str, what: str) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_VALUE_CHANGED,
        symbol=name,
        description=what,
        old_value=before,
        new_value=after,
    )


@registry.detector(
    "public_macro_constants", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_constants(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Macros of the old headers, read from the two inventories."""
    if not _comparable(old, new)[0]:
        return []
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    declared, elsewhere = declared_names(new), _Elsewhere(right)
    changes = []
    for name in macro_names(left):
        before, after = left[name], right.get(name)
        if is_marker(before) or environment_differs(name, left, right):
            continue
        shown = display_value(before)
        if after is None:
            if name in elsewhere or _still_declared(name, before, declared):
                continue
            changes.append(
                Change(
                    kind=ChangeKind.PUBLIC_MACRO_REMOVED,
                    symbol=name,
                    description=f"Public macro {name!r} was removed from the header.",
                    old_value=shown,
                    new_value="",
                )
            )
        elif macro_change(before, after):
            now = display_value(after)
            what = f"Public macro {name!r} changed value from {shown} to {now}."
            changes.append(_value_changed(name, shown, now, what))
    return changes


@registry.detector(
    "public_macro_enumerators", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_enumerators(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Names whose value comes from a macro on one side and an enumerator on
    the other. A macro replaces the enumerator of the same name in every later
    use, so a rebuilt client gets the macro's value though the enum is equal."""
    if not _comparable(old, new)[0]:
        return []
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    before_values, after_values = selector_values(old), selector_values(new)
    changes = []
    for name in sorted(before_values.keys() & right.keys()):
        hides = not is_integer_value(left.get(name, ""))
        if hides == (right[name] == SELF_VALUE):
            continue  # Two enumerators, or two macros: compared elsewhere.
        before, after = before_values[name], after_values[name]
        if (
            not is_integer_value(before)
            or not is_integer_value(after)
            or before == after
            or environment_differs(name, left, right)
        ):
            continue
        what = (
            f"New public macro {name!r} replaces the enumerator "
            f"with value {before} by {after}."
            if hides
            else f"Public macro {name!r} changed value from {before} to {after}."
        )
        changes.append(_value_changed(name, before, after, what))
    return changes
