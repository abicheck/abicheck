# SPDX-License-Identifier: Apache-2.0
"""Compare the macros of one public header, taken under the same predefines.

A macro has no symbol: a built client has its expansion compiled in, and only a
rebuilt one meets the new definition. So no finding here is a binary break. What
each one says follows from what the two definitions prove:

* a name that is gone, takes other arguments, or is another constant is a source
  break (``PUBLIC_MACRO_REMOVED``, ``PUBLIC_MACRO_VALUE_CHANGED``);
* an expansion that differs with no proof of what a use then gives is a risk
  (``PUBLIC_MACRO_EXPANSION_CHANGED``);
* two spellings of one constant, and specifiers a declaration carries
  (``API_EXPORT``), are no change of the macro.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.macro_definitions import (
    Definition,
    MacroTable,
    evaluate,
    is_decoration,
)
from ..model.public_macro_values import (
    ALL_NAMES,
    CONTEXT_KEYS,
    GUARD_VALUE,
    NAMES_KEY,
    SELF_VALUE,
    UNMODELLED_VALUE,
)
from ..model.surface_facts import is_header_declared

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def _comparable(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str | None]:
    left, right = old.public_macro_constants, new.public_macro_constants
    if (
        not left
        or not right
        or any(not left.get(key) or left[key] != right.get(key) for key in CONTEXT_KEYS)
    ):
        return False, "requires comparable public macro inventories on both sides"
    return True, None


def has_all_names(old: AbiSnapshot, new: AbiSnapshot) -> bool:
    """Whether both inventories hold every macro, so a missing name is absent."""
    return all(
        (s.public_macro_constants or {}).get(NAMES_KEY) == ALL_NAMES for s in (old, new)
    )


def _is_cxx(snapshot: AbiSnapshot) -> bool:
    return snapshot.language_profile != "c"


def _enumerators(snapshot: AbiSnapshot) -> dict[str, str]:
    return {
        member.name: str(member.value)
        for enum in snapshot.declarations.enums
        if enum.is_scoped is not True and "::" not in (enum.qualified_name or "")
        for member in enum.members
    }


def selector_values(snapshot: AbiSnapshot) -> dict[str, str]:
    """What an unscoped C name reads as in a client: its enumeration constant,
    unless a macro replaces it. ``#define NAME NAME`` replaces nothing. A macro
    that is an integer constant expression reads as its value."""
    values = _enumerators(snapshot)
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


#: The library's own release number. Every release changes it, and a client that
#: reads it asks for exactly that. A version of a format, protocol or interface
#: is a contract instead.
_RELEASE = re.compile(
    r"(?i)(?:\w*_)?VER(?:SION)?(?:_?(?:MAJOR|MINOR|PATCH|MICRO|TEENY|TWEAK|BUILD"
    r"|REVISION|RELEASE|NUM|NUMBER|INT|HEX|STR|STRING|SUFFIX|FULL))*"
    r"|(?:\w*_)?(?:MAJOR|MINOR|PATCH|MICRO|BUILD|REVISION)_VER(?:SION)?"
)
_CONTRACT = re.compile(
    r"(?i)(?:^|_)(?:ABI|API|PROTO|PROTOCOL|STRUCT|FORMAT|FILE|SCHEMA|INTERFACE|IFACE"
    r"|WIRE|PLUGIN|MODULE|MIN|MINIMUM|MAX|SO|SONAME)(?:_|VER)"
)


def _is_release_number(name: str) -> bool:
    return bool(_RELEASE.fullmatch(name)) and not _CONTRACT.search(name)


def _value_changed(name: str, before: str, after: str, what: str) -> Change:
    kind = (
        ChangeKind.PUBLIC_MACRO_VERSION_CHANGED
        if _is_release_number(name)
        else ChangeKind.PUBLIC_MACRO_VALUE_CHANGED
    )
    return Change(
        kind=kind, symbol=name, description=what, old_value=before, new_value=after
    )


def _removed(name: str, before: str) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_REMOVED,
        symbol=name,
        description=f"Public macro {name!r} was removed from the header.",
        old_value=before,
        new_value="",
    )


def _expansion_changed(name: str, before: str, after: str, what: str) -> Change:
    return Change(
        kind=ChangeKind.PUBLIC_MACRO_EXPANSION_CHANGED,
        symbol=name,
        description=what,
        old_value=before,
        new_value=after,
    )


@registry.detector(
    "public_macro_constants", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_constants(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Macros of the old header, read from the two inventories alone.

    A name another declaration of the new header takes over is compared by
    :func:`diff_public_macro_declarations`, which needs that declaration."""
    if not _comparable(old, new)[0]:
        return []
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    if not has_all_names(old, new):
        return _plain_integer_changes(left, right)
    before, after = MacroTable(left), MacroTable(right)
    changes = []
    for name in sorted(left.keys() & right.keys()):
        a, b = before.get(name), after.get(name)
        if name.isidentifier() and a is not None and b is not None:
            change = _compare(name, before, after, _is_cxx(old))
            if change is not None:
                changes.append(change)
    return changes


def _plain_integer_changes(left: dict[str, str], right: dict[str, str]) -> list[Change]:
    """All an inventory of plain integers can show."""
    changes = []
    for name, before in sorted(left.items()):
        # Only identifiers can name macros. Context keys never qualify.
        if not name.isidentifier() or not before.isdecimal():
            continue
        after = right.get(name)
        if after is None:
            changes.append(_removed(name, before))
        elif after.isdecimal() and before != after:
            what = f"Public macro {name!r} changed value from {before} to {after}."
            changes.append(_value_changed(name, before, after, what))
    return changes


def _compare(
    name: str, before: MacroTable, after: MacroTable, cxx: bool
) -> Change | None:
    """The finding for a macro both headers define, or None for the same one."""
    a, b = before.get(name), after.get(name)
    assert a is not None and b is not None
    old_text, new_text = before.expansion(name), after.expansion(name)
    shown = a.spelling(), b.spelling()
    if not _same_calls(a, b):
        what = (
            f"Public macro {name!r} is used another way: {_form(a)} became {_form(b)}. "
            "A use written for the old form does not compile."
        )
        return _value_changed(name, *shown, what)
    if old_text == new_text and (a.params is None) == (b.params is None):
        return None
    if is_decoration(old_text) and is_decoration(new_text):
        return None
    if a.params is None and b.params is None:
        x, y = evaluate(old_text, cxx=cxx), evaluate(new_text, cxx=cxx)
        if x is not None and y is not None:
            if x == y:
                return None
            if x.value != y.value:
                shown = x.spelling(), y.spelling()
                what = f"Public macro {name!r} changed value from {shown[0]} to {shown[1]}."
                return _value_changed(name, *shown, what)
            what = (
                f"Public macro {name!r} keeps its value and changes its type from "
                f"{x.type} to {y.type}. A comparison, an overload or a format string "
                "that uses it can give another result."
            )
            return _expansion_changed(name, *shown, what)
    what = (
        f"Public macro {name!r} expands to other text. Rebuilt code gets the new "
        "expansion; built code keeps the old one."
    )
    return _expansion_changed(name, *shown, what)


def _form(d: Definition) -> str:
    if d.params is None:
        return "an object-like macro"
    n = d.fixed
    more = " or more" if d.variadic else ""
    return f"a macro of {n}{more} argument{'' if n == 1 and not more else 's'}"


def _names_one(d: Definition) -> bool:
    """``#define open open64``: a call of it is a call of what it names."""
    return (
        d.params is None
        and len(d.body) == 1
        and d.body[0].isidentifier()
        and not d.variadic
    )


def _same_calls(a: Definition, b: Definition) -> bool:
    """Whether every use *a* allows is written the same way for *b*."""
    if a.params is None or b.params is None:
        return a.params is b.params or _names_one(a) or _names_one(b)
    if b.variadic:
        return b.fixed <= a.fixed
    return not a.variadic and a.fixed == b.fixed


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
        changes.append(_value_changed(name, before, after, what))
    return changes


def _both_macros(left: dict[str, str], right: dict[str, str], name: str) -> bool:
    markers = (SELF_VALUE, GUARD_VALUE, UNMODELLED_VALUE, None)
    return left.get(name) not in markers and right.get(name) not in markers


@registry.detector(
    "public_macro_declarations", requires_support=_comparable, support_is_trigger=True
)
def diff_public_macro_declarations(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """Macro names only one header defines, next to the declarations a client
    writes the same way. Needs inventories that hold every name."""
    if not _comparable(old, new)[0] or not has_all_names(old, new):
        return []
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    before, after = MacroTable(left), MacroTable(right)
    old_values, new_values = selector_values(old), selector_values(new)
    constants = {**new.declarations.constants, **_enumerators(new)}
    functions: dict[str, set[int]] = {}
    for f in new.declarations.functions:
        if is_header_declared(f):
            functions.setdefault(f.name, set()).add(len(f.params))
    changes = []
    for name in sorted(left.keys() - right.keys()):
        d = before.get(name)
        if name.isidentifier() and d is not None:
            changes.append(
                _became_constant(name, d, old_values[name], constants)
                or _became_function(name, d, functions.get(name, set()))
                or _removed(name, d.spelling())
            )
    declared = declared_names(old)
    for name in sorted(right.keys() - left.keys()):
        d = after.get(name)
        if not name.isidentifier() or d is None:
            continue
        shown = d.spelling()
        if name in old_values and _is_integer(new_values[name]):
            continue  # An enumerator's value: the detector above.
        if name in declared or name in old_values:
            what = (
                f"New public macro {name!r} replaces the declaration of that name. "
                "Rebuilt code gets the macro; built code keeps the declaration."
            )
            changes.append(_expansion_changed(name, "", shown, what))
            continue
        changes.append(
            Change(
                kind=ChangeKind.PUBLIC_MACRO_ADDED,
                symbol=name,
                description=f"New public macro {name!r}.",
                old_value="",
                new_value=shown,
            )
        )
    return changes


def _became_constant(
    name: str, d: Definition, before: str, constants: dict[str, str]
) -> Change | None:
    """The finding for a macro whose uses now read a declared constant."""
    after = constants.get(name)
    if d.params is not None or after is None:
        return None
    if _is_integer(before) and _is_integer(after) and before != after:
        what = (
            f"Public macro {name!r} became a constant of value {after}, not {before}."
        )
        return _value_changed(name, before, after, what)
    what = (
        f"Public macro {name!r} became a declared constant. A client that tests "
        "it in #if or #ifdef takes another branch."
    )
    return _expansion_changed(name, d.spelling(), after, what)


def _became_function(name: str, d: Definition, arities: set[int]) -> Change | None:
    """The finding for a macro whose calls now go to a declared function."""
    if d.fixed not in arities if d.params is not None else not _names_one(d):
        return None
    if not arities:
        return None
    what = (
        f"Public macro {name!r} became a function. Its arguments convert to "
        "the parameter types, and a call is no longer an expansion."
    )
    return _expansion_changed(name, d.spelling(), "function", what)


def declared_names(snapshot: AbiSnapshot) -> set[str]:
    """Names a client of the header writes, which a macro would replace.

    An enumerator is not one: :func:`selector_values` covers it."""
    d = snapshot.declarations
    names = {f.name for f in d.functions if is_header_declared(f)}
    names |= {v.name for v in d.variables if is_header_declared(v)}
    names.update((record.name for record in d.types), (enum.name for enum in d.enums))
    return {name for name in names.union(d.typedefs) if name.isidentifier()}
