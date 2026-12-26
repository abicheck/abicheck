# SPDX-License-Identifier: Apache-2.0
"""A named constant that moved between its declaration forms.

``#define LIMIT 5``, ``enum { LIMIT = 5 };`` and ``constexpr int LIMIT = 5;``
give a caller the same name with the same value. Each form is recorded and
compared by its own detector, so a move reads as one form removed and another
added. Here the two sides' forms are joined by qualified name: one finding says
that the form changed, or that the value did. What a caller can still notice of
a changed form (``#if`` and ``#ifdef``, the address, the name's scope) is the
finding's risk.

In C a ``const`` object is not a constant expression ([C17 6.6]), so a
move to one takes away array bounds and case labels: that stays a removal. The
opposite move gives a C caller more. The same holds in both languages for a
floating or string constant: an object is no operand of literal concatenation,
and a ``const double`` no constant expression.
"""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.header_only_definition import (
    is_header_only_variable,
    qualified_source_name,
)
from ..model.identity import InlineNamespace, Namespace, Record
from ..model.macro_definitions import MacroTable
from ..model.public_macro_values import (
    client_macros,
    incomparable_context,
    is_constant_string_type,
    is_integer_value,
    is_plain_string,
    is_string_value,
)
from ..model.resolved_constants import resolved_constant_values
from ..model.snapshot import AbiSnapshot
from ..model.source_contract_evidence import public_reachability
from ..model.unnamed_enums import ENUMERATOR_PREFIX
from .macro_environment import environment_names

_MACRO, _ENUMERATOR, _CONSTANT = "macro", "enumerator", "constant"

_KINDS = frozenset(
    {
        ChangeKind.PUBLIC_MACRO_REMOVED,
        ChangeKind.PUBLIC_MACRO_ADDED,
        ChangeKind.PUBLIC_MACRO_EXPANSION_CHANGED,
        ChangeKind.TYPE_REMOVED,
        ChangeKind.TYPE_ADDED,
        ChangeKind.VAR_REMOVED,
        ChangeKind.VAR_ADDED,
        ChangeKind.CONSTANT_REMOVED,
        ChangeKind.CONSTANT_ADDED,
        # A form's own detector may already have read the new value.
        ChangeKind.PUBLIC_MACRO_VALUE_CHANGED,
        ChangeKind.CONSTANT_CHANGED,
    }
)
_TRIGGERS = frozenset(
    {
        ChangeKind.PUBLIC_MACRO_REMOVED,
        # The macro is gone, and its comparison read the constant that took over.
        ChangeKind.PUBLIC_MACRO_VALUE_CHANGED,
        ChangeKind.PUBLIC_MACRO_EXPANSION_CHANGED,
        ChangeKind.TYPE_REMOVED,
        ChangeKind.CONSTANT_REMOVED,
    }
)


def _enumerator_name(name: str) -> str | None:
    """``LIMIT`` for the record of the unnamed enum's constant ``LIMIT``."""
    head, marker, tail = name.rpartition(ENUMERATOR_PREFIX)
    return head + tail.removesuffix("]") if marker else None


class _Forms:
    """The one form each constant of a snapshot has, by name.

    A value is spelled as the macro inventory spells it: a decimal integer, or
    a normalized floating or string literal."""

    def __init__(self, snapshot: AbiSnapshot, *, macros: bool) -> None:
        self.values: dict[str, tuple[str, str]] = {}
        self._symbols: dict[str, str] = {}
        #: Names that no single header-only constant answers for.
        ambiguous: set[str] = set()

        def record(name: str, form: str, value: str) -> None:
            if name in self.values:
                ambiguous.add(name)
            self.values[name] = (form, value)

        if macros:
            inventory = snapshot.public_macro_constants or {}
            table, cxx = MacroTable(inventory), snapshot.language_profile != "c"
            for name in sorted(client_macros(inventory)):
                d = table.get(name)
                if d is None or d.params is not None:
                    continue
                if (number := table.constant(name, cxx=cxx)) is not None:
                    record(name, _MACRO, number.spelling())
        for enum in snapshot.declarations.enums:
            constant = _enumerator_name(enum.qualified_name or enum.name)
            if constant is not None and len(enum.members) == 1:
                record(constant, _ENUMERATOR, str(enum.members[0].value))
        resolved = resolved_constant_values(snapshot)
        for variable in snapshot.declarations.variables:
            name = qualified_source_name(variable)
            category, text = resolved.get(name, ("", ""))
            if category not in ("integer", "floating"):
                text = ""
                if is_constant_string_type(variable.type):
                    text = snapshot.declarations.constants.get(name, "")
                    text = text if is_string_value(text) else ""
            if text and is_header_only_variable(variable, snapshot):
                record(name, _CONSTANT, text)
                self._symbols[variable.mangled] = name
        for name in ambiguous:
            del self.values[name]

    def name_of(self, change: Change) -> str:
        """The constant a finding of one of :data:`_KINDS` is about."""
        if change.kind in (ChangeKind.TYPE_REMOVED, ChangeKind.TYPE_ADDED):
            leaf = _enumerator_name(change.symbol)
            if leaf is None or change.entity_id is None:
                return leaf or ""
            scope = [
                part.name
                for part in change.entity_id.scope
                if isinstance(part, (Namespace, InlineNamespace, Record))
            ]
            return "::".join((*scope, leaf.rpartition("::")[2]))
        return self._symbols.get(change.symbol, change.symbol)


def _joins(old: tuple[str, str], new: tuple[str, str], *, c: bool) -> bool:
    """Whether the two forms are one constant that a caller can go on using."""
    (old_form, before), (new_form, after) = old, new
    if old_form == new_form:
        return False
    integers = is_integer_value(before) and is_integer_value(after)
    if new_form == _CONSTANT and (c or not integers):
        return False
    if integers or before == after:
        return True
    # ``3`` for ``3.0`` divides differently, and two spellings of one string
    # must not read as two values.
    if is_integer_value(before) or is_integer_value(after):
        return False
    if not is_string_value(before) and not is_string_value(after):
        return True
    return is_plain_string(before) and is_plain_string(after)


def join_constant_forms(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* with each moved constant's removal and addition as one."""
    if not any(change.kind in _TRIGGERS for change in changes):
        return changes
    left, right = old.public_macro_constants or {}, new.public_macro_constants or {}
    macros = not incomparable_context(left, right)
    before, after = (_Forms(side, macros=macros) for side in (old, new))
    moved = {
        name
        for name in before.values.keys() & after.values.keys()
        if _joins(
            before.values[name], after.values[name], c=new.language_profile == "c"
        )
    }
    if macros:
        moved -= environment_names(left, right)
    if not moved:
        return changes
    removed = {
        before.name_of(change) for change in changes if change.kind in _TRIGGERS
    } & moved

    def joined(change: Change) -> bool:
        return change.kind in _KINDS and any(
            side.name_of(change) in removed for side in (before, after)
        )

    return [
        *(change for change in changes if not joined(change)),
        *(
            _finding(name, before.values[name], after.values[name])
            for name in sorted(removed)
        ),
    ]


def _finding(name: str, old: tuple[str, str], new: tuple[str, str]) -> Change:
    (old_form, old_value), (new_form, new_value) = old, new
    if old_value == new_value:
        kind = ChangeKind.PUBLIC_CONSTANT_FORM_CHANGED
        what = (
            f"Public constant {name!r} keeps the value {old_value} but is now "
            f"declared as {_ARTICLE[new_form]}, not {_ARTICLE[old_form]}."
        )
        values = (old_form, new_form)
    else:
        kind = _OTHER_VALUE[old_form]
        what = (
            f"Public constant {name!r} changed value from {old_value} "
            f"({old_form}) to {new_value} ({new_form})."
        )
        values = (old_value, new_value)
    return make_change(
        kind,
        symbol=name,
        name=name,
        description=what,
        old_value=values[0],
        new_value=values[1],
        **public_reachability(True),
    )


#: Existing callers hold the value the old form gave them, so another value is
#: judged as it is for that form.
_OTHER_VALUE = {
    _MACRO: ChangeKind.PUBLIC_MACRO_VALUE_CHANGED,
    _ENUMERATOR: ChangeKind.ENUM_MEMBER_VALUE_CHANGED,
    _CONSTANT: ChangeKind.CONSTANT_CHANGED,
}
_ARTICLE = {
    _MACRO: "a macro",
    _ENUMERATOR: "an enumerator",
    _CONSTANT: "a constant object",
}
