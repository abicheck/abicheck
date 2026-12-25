# SPDX-License-Identifier: Apache-2.0
"""Whether an operator added beside another can be meant by an old expression.

Every ``operator==`` of a namespace shares one name, whatever class it
compares. An expression names no function, it offers operands ([over.match.oper]),
so an operator over other classes changes no old use, unless an object of such
a class reached the old operator through a base class or a conversion.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from ..model.mangled_name import itanium_scope_components
from .constructor_replacement import constructed_class

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function

__all__ = ["operators_of_other_types"]

#: Itanium codes of operators no expression selects by its operands.
_NOT_BY_OPERANDS = frozenset({"cv", "nw", "na", "dl", "da"})


def _operator_code(function: Function) -> str | None:
    """The Itanium operator code (``eq``, ``cv`` for a conversion function)."""
    last = (itanium_scope_components(function.mangled) or [""])[-1]
    head, _, code = last.strip("{}").partition(":")
    return code.partition(":")[0] if head == "op" else None


def _operand_types(function: Function) -> frozenset[str] | None:
    """The records and enums the parameters name; ``None`` when unresolved."""
    found: set[str] = set()
    for param in function.params:
        fact = param.type_identities_fact
        if fact is None or not fact.is_present:
            return None
        found.update(fact.value or ())
    return frozenset(found)


def _reaches(source: str, targets: frozenset[str], side: AbiSnapshot) -> bool:
    """Whether a *source* object converts to one of *targets*: through a base,
    a conversion function, or a constructor that takes it."""
    records = {t.qualified_name or t.name: t for t in side.declarations.types}
    pending, seen = [source], set()
    while pending:
        name = pending.pop()
        if name in targets:
            return True
        if name in seen or (record := records.get(name)) is None:
            continue
        seen.add(name)
        for fact in (record.bases_fact, record.virtual_bases_fact):
            for base in (fact.value or ()) if fact is not None else ():
                leaf = base.rpartition("::")[2]
                pending += [r for r in records if r.rpartition("::")[2] == leaf]
    for function in side.declarations.functions:
        returned = function.return_type_identities_fact
        if (
            _operator_code(function) == "cv"
            and returned is not None
            and targets & set(returned.value or ())
        ):
            return True
        if constructed_class(function) in targets and source in (
            _operand_types(function) or ()
        ):
            return True
    return False


def operators_of_other_types(
    original: Function, added: Iterable[Function], old: AbiSnapshot
) -> bool:
    """Whether *original* is an operator and no *added* one takes a class or
    enum of its operands, or one the old release converts to them."""
    if (_operator_code(original) or "cv") in _NOT_BY_OPERANDS:
        return False
    before = _operand_types(original)
    if not before:
        return False
    for types in map(_operand_types, added):
        if not types or any(_reaches(name, before, old) for name in types):
            return False
    return True
