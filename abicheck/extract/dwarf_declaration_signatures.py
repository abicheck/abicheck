# SPDX-License-Identifier: Apache-2.0
"""Keep exported DWARF types independently of the header declaration view."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..dwarf_utils import resolve_type_die
from ..model import Fact, Function, Variable
from ..model.dwarf_facts import (
    DwarfFunctionSignature,
    DwarfParameterSignature,
    DwarfVariableSignature,
)
from ..model.surface_facts import is_binary_exported
from .dwarf_member_pointer import scoped_die_name

_TYPE_WRAPPERS = frozenset(
    {
        "DW_TAG_const_type",
        "DW_TAG_volatile_type",
        "DW_TAG_restrict_type",
        "DW_TAG_typedef",
    }
)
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


def value_record_identity(die: Any, cu: Any) -> Fact[tuple[str, ...]] | None:
    """Capture the named record reached through a parameter's by-value DIE."""
    for _ in range(11):
        target = resolve_type_die(die, cu)
        if target is None:
            break
        if target.tag not in _TYPE_WRAPPERS:
            if target.tag in _RECORD_TAGS and (name := scoped_die_name(target)):
                return Fact.present((name,))
            break
        die = target
    return None


def _value_record_identity(fact: Fact[tuple[str, ...]] | None) -> str | None:
    return (
        fact.value[0] if fact is not None and fact.is_present and fact.value else None
    )


def capture_dwarf_function_signatures(
    functions: Iterable[Function],
) -> dict[str, DwarfFunctionSignature]:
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
                    _value_record_identity(parameter.type_identities_fact),
                )
                for parameter in function.params
            ),
            function.is_variadic,
            function.is_virtual,
            function.return_type_abi_fact,
        )
        for function in functions
        if is_binary_exported(function)
    }


def capture_dwarf_variable_signatures(
    variables: Iterable[Variable],
) -> dict[str, DwarfVariableSignature]:
    return {
        variable.mangled: DwarfVariableSignature(
            variable.name,
            variable.type,
            variable.is_const,
            variable.alignment_bits_fact,
            variable.type_abi_fact,
        )
        for variable in variables
        if is_binary_exported(variable)
    }
