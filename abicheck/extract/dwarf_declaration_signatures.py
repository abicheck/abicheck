# SPDX-License-Identifier: Apache-2.0
"""Keep exported DWARF types independently of the header declaration view."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from ..dwarf_utils import resolve_type_die
from ..model import Function, Param, ParamKind, Variable
from ..model.dwarf_facts import (
    DwarfFunctionSignature,
    DwarfParameterSignature,
    DwarfVariableSignature,
)
from ..model.resolved_type import (
    RETURN_SLOT,
    VARIABLE_SLOT,
    parameter_slot,
    slot_key,
)
from ..model.surface_facts import is_binary_exported

_TYPE_WRAPPERS = frozenset(
    {
        "DW_TAG_const_type",
        "DW_TAG_volatile_type",
        "DW_TAG_restrict_type",
        "DW_TAG_atomic_type",
        "DW_TAG_typedef",
    }
)
_TYPE_NAME = re.compile(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*")
_RECORD_TAGS = frozenset(
    {"DW_TAG_class_type", "DW_TAG_structure_type", "DW_TAG_union_type"}
)


def pointer_depth(die: Any, cu: Any) -> int:
    """Count pointer wrappers through cv qualifiers and typedefs."""
    depth = 0
    for _ in range(11):
        target = resolve_type_die(die, cu)
        if target is None:
            break
        if target.tag == "DW_TAG_pointer_type":
            depth += 1
        elif target.tag not in _TYPE_WRAPPERS:
            break
        die = target
    return depth


def _value_record_identity(parameter: Param) -> str | None:
    """The record or enum *parameter* takes by value."""
    fact = parameter.type_identities_fact
    if (
        fact is None
        or not fact.is_present
        or not fact.value
        or parameter.kind is not ParamKind.VALUE
        or parameter.type_abi_fact is not None
    ):
        return None
    return fact.value[0]


def capture_dwarf_function_signatures(
    functions: Iterable[Function],
    slots: Mapping[str, str] | None = None,
) -> dict[str, DwarfFunctionSignature]:
    """*slots* is the resolved-type table of *functions*' own debug information,
    given when the snapshot will hold another producer's table."""
    slots = slots or {}
    return {
        function.mangled: DwarfFunctionSignature(
            function.name,
            function.return_type,
            function.return_pointer_depth,
            tuple(
                DwarfParameterSignature(
                    parameter.name,
                    parameter.type,
                    parameter.pointer_depth,
                    parameter.type_abi_fact,
                    _value_record_identity(parameter),
                    slots.get(slot_key(parameter_slot(i), function.mangled)),
                )
                for i, parameter in enumerate(function.params)
            ),
            function.is_variadic,
            function.is_virtual,
            function.return_type_abi_fact,
            slots.get(slot_key(RETURN_SLOT, function.mangled)),
        )
        for function in functions
        if is_binary_exported(function)
    }


def capture_signature_typedefs(
    functions: Iterable[Function],
    variables: Iterable[Variable],
    typedefs: Mapping[str, str],
) -> dict[str, str]:
    """The *typedefs* a captured signature names, also through another one.

    Without them a slot that went from a typedef to the type it names reads as
    another type once the header's own typedefs are left out."""
    todo = [v.type for v in variables if is_binary_exported(v)]
    for function in functions:
        if is_binary_exported(function):
            todo += [function.return_type, *(p.type for p in function.params)]
    found: dict[str, str] = {}
    while todo:
        for name in _TYPE_NAME.findall(todo.pop()):
            if name in typedefs and name not in found:
                found[name] = typedefs[name]
                todo.append(typedefs[name])
    return found


def capture_dwarf_variable_signatures(
    variables: Iterable[Variable],
    slots: Mapping[str, str] | None = None,
) -> dict[str, DwarfVariableSignature]:
    slots = slots or {}
    return {
        variable.mangled: DwarfVariableSignature(
            variable.name,
            variable.type,
            variable.is_const,
            variable.alignment_bits_fact,
            variable.type_abi_fact,
            slots.get(slot_key(VARIABLE_SLOT, variable.mangled)),
        )
        for variable in variables
        if is_binary_exported(variable)
    }
