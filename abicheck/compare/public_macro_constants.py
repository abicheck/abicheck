# SPDX-License-Identifier: Apache-2.0
"""Compare the macros of the public headers, taken under the same predefines.

A macro has no symbol: a built client has its expansion compiled in, and only a
rebuilt one meets the new definition. So no finding here is a binary break. What
each one says follows from what the two definitions prove:

* a name that is gone, takes other arguments, is another constant, or replaces a
  declared name by text no use of it can hold is a source break
  (``PUBLIC_MACRO_REMOVED``, ``PUBLIC_MACRO_VALUE_CHANGED``);
* an expansion that differs with no proof of what a use then gives is a risk
  (``PUBLIC_MACRO_EXPANSION_CHANGED``);
* the release number of the library is another one in every release
  (``PUBLIC_MACRO_VERSION_CHANGED``);
* two spellings of one constant, and specifiers that change nothing a client
  declares with them (``API_EXPORT``), are no change of the macro.

A macro can expand through one of a system header. When one release includes that
header and the other does not, the definition is read for both. When both include
it and it differs, the two were not read on the same system: a macro that differs
only through it is no finding, and :func:`differing_through_system` names it for
the report.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.macro_constants import evaluate
from ..model.macro_definitions import MacroTable
from ..model.public_macro_values import (
    ALL_NAMES,
    CONTEXT_KEYS,
    GUARD_VALUE,
    NAMES_KEY,
    SELF_VALUE,
    UNMODELLED_VALUE,
    UNRECORDED_KEY,
)
from .macro_definition_change import (
    MacroComparison,
    expansion_changed,
    macro_became_declaration,
    macro_change,
    macro_removed,
    value_changed,
)
from .macro_hidden_names import (
    ClientNames,
    client_names,
    enumerators,
    member_names,
    replaced_declaration,
)

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def _comparable(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str | None]:
    left, right = old.public_macro_constants, new.public_macro_constants
    if (
        not left
        or not right
        or any(not left.get(key) or left[key] != right.get(key) for key in CONTEXT_KEYS)
        or left.get(UNRECORDED_KEY) != right.get(UNRECORDED_KEY)
    ):
        return False, "requires comparable public macro inventories on both sides"
    return True, None


def has_all_names(old: AbiSnapshot, new: AbiSnapshot) -> bool:
    """Whether both inventories hold every macro, so a missing name is absent."""
    return all(
        (s.public_macro_constants or {}).get(NAMES_KEY) == ALL_NAMES for s in (old, new)
    )


def macro_tables(old: AbiSnapshot, new: AbiSnapshot) -> tuple[MacroTable, MacroTable]:
    """The macros of both headers. The old one reads the system headers that the
    new one added as well: a client that used them had to include them."""
    after = MacroTable(new.public_macro_constants or {})
    return MacroTable(old.public_macro_constants or {}).with_system_of(after), after


def differing_through_system(old: AbiSnapshot, new: AbiSnapshot) -> list[str]:
    """The public macros that differ only because a system header does."""
    before, after = macro_tables(old, new)
    macros = MacroComparison(before, after, cxx=_is_cxx(old), library=new.library)
    return [name for name in macros.names() if macros.only_the_system(name)]


def _is_cxx(snapshot: AbiSnapshot) -> bool:
    return snapshot.language_profile != "c"


def selector_values(snapshot: AbiSnapshot) -> dict[str, str]:
    """What an unscoped C name reads as in a client: its enumeration constant,
    unless a macro replaces it. ``#define NAME NAME`` replaces nothing. A macro
    that is an integer constant expression reads as its value."""
    values = enumerators(snapshot)
    entries = snapshot.public_macro_constants or {}
    table = MacroTable(entries)
    for name, value in entries.items():
        if not name.isidentifier() or (value == SELF_VALUE and name in values):
            continue
        d = table.get(name)
        if d is not None and d.params is None:
            constant = evaluate(table.expansion(name), cxx=_is_cxx(snapshot))
            if constant is not None and isinstance(constant.value, int):
                value = str(constant.value)
        values[name] = value
    return values


def _is_integer(value: str) -> bool:
    return value.lstrip("-").isdecimal()


@registry.detector(
    "public_macro_constants", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_constants(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Macros of the old header, read from the two inventories alone.

    A name another declaration of the new header takes over, or that stands for
    a function on one side, is compared by :func:`diff_public_macro_declarations`,
    which needs that declaration."""
    if not _comparable(old, new)[0]:
        return []
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    if not has_all_names(old, new):
        return _plain_integer_changes(left, right)
    macros = MacroComparison(
        *macro_tables(old, new), cxx=_is_cxx(old), library=new.library
    )
    return [
        change
        for name in macros.names()
        if not macros.needs_declaration(name)
        and (change := macro_change(macros, name)) is not None
    ]


def _plain_integer_changes(left: dict[str, str], right: dict[str, str]) -> list[Change]:
    """All an inventory of plain integers can show."""
    changes = []
    for name, before in sorted(left.items()):
        # Only identifiers can name macros. Context keys never qualify.
        if not name.isidentifier() or not before.isdecimal():
            continue
        after = right.get(name)
        if after is None:
            changes.append(macro_removed(name, before))
        elif after.isdecimal() and before != after:
            what = f"Public macro {name!r} changed value from {before} to {after}."
            changes.append(value_changed(name, before, after, what))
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
        hides = not left.get(name, "").isdecimal()
        if hides == (right[name] == SELF_VALUE) or _both_macros(left, right, name):
            continue  # Two enumerators, or two macros: compared elsewhere.
        before, after = before_values[name], after_values[name]
        if not _is_integer(before) or not _is_integer(after) or before == after:
            continue
        what = (
            f"New public macro {name!r} replaces the enumerator "
            f"with value {before} by {after}."
            if hides
            else f"Public macro {name!r} changed value from {before} to {after}."
        )
        changes.append(value_changed(name, before, after, what))
    return changes


def _both_macros(left: dict[str, str], right: dict[str, str], name: str) -> bool:
    markers = (SELF_VALUE, GUARD_VALUE, UNMODELLED_VALUE, None)
    return left.get(name) not in markers and right.get(name) not in markers


@registry.detector(
    "public_macro_declarations", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_declarations(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Macros whose uses a declaration decides: a name only one header defines,
    next to what the other one declares, and a name that stands for a function.
    Needs inventories that hold every name."""
    if not _comparable(old, new)[0] or not has_all_names(old, new):
        return []
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    before, after = macro_tables(old, new)
    old_values, new_values = selector_values(old), selector_values(new)
    known, declared, cxx = client_names(old), client_names(new), _is_cxx(old)
    macros = MacroComparison(
        before,
        after,
        cxx=cxx,
        old_calls=known.calls,
        new_calls=declared.calls,
        library=new.library,
    )
    changes = [
        change
        for name in macros.names()
        if macros.needs_declaration(name) and (change := macro_change(macros, name))
    ]
    for name in sorted(before.public_names() - right.keys()):
        d = before.get(name)
        if d is None or after.context(name) is not None:
            continue  # It moved into a header this one includes.
        changes.append(
            _became_constant(name, before, old_values[name], declared, cxx)
            or _became_other(name, before, declared, cxx)
            or macro_removed(name, d.spelling())
        )
    added = sorted(after.public_names() - left.keys())
    members = member_names(old) if added else frozenset()
    for name in added:
        d = after.get(name)
        if d is None or before.context(name) is not None:
            continue
        if name in old_values and _is_integer(new_values[name]):
            if new_values[name] != old_values[name]:
                continue  # An enumerator's value: the detector above.
            if not (cxx and name in members):
                continue
        changes.append(
            replaced_declaration(name, after, known, members, cxx)
            or Change(
                kind=ChangeKind.PUBLIC_MACRO_ADDED,
                symbol=name,
                description=f"New public macro {name!r}.",
                old_value="",
                new_value=d.spelling(),
            )
        )
    return changes


def _became_constant(
    name: str, table: MacroTable, before: str, declared: ClientNames, cxx: bool
) -> Change | None:
    """The finding for a macro whose uses now read a declared constant."""
    d, after = table.get(name), declared.constants.get(name)
    if d is None or d.params is not None or after is None:
        return None
    old = evaluate(table.expansion(name), cxx=cxx)
    new = evaluate(MacroTable({name: f"={after}"}).expansion(name), cxx=cxx)
    if old is not None and new is not None and old.value != new.value:
        what = (
            f"Public macro {name!r} became a constant of value {after}, "
            f"not {old.spelling()}."
        )
        return value_changed(name, before, after, what)
    if old is not None and not cxx and name not in declared.enumerators:
        what = (
            f"Public macro {name!r} became a const object. In C that is no constant "
            "expression: an array bound or a case label with it does not compile."
        )
        return value_changed(name, before, after, what)
    what = (
        f"Public macro {name!r} became a declared constant. A client that tests "
        "it in #if or #ifdef takes another branch."
    )
    return expansion_changed(name, d.spelling(), after, what)


def _became_other(
    name: str, table: MacroTable, declared: ClientNames, cxx: bool
) -> Change | None:
    """The finding for a macro whose uses now name a function, an object or a
    type."""
    d = table.get(name)
    counts = declared.calls.get(name)
    if d is None or counts is None:
        return None
    if d.params is None:
        if evaluate(table.expansion(name), cxx=cxx) is not None or (
            counts and not d.names
        ):
            return None  # Neither is a constant expression, nor read as one.
        return macro_became_declaration(name, d.spelling())
    if d.fixed not in counts:
        return None
    what = (
        f"Public macro {name!r} became a function. Its arguments convert to "
        "the parameter types, and a call is no longer an expansion."
    )
    return expansion_changed(name, d.spelling(), "function", what)
