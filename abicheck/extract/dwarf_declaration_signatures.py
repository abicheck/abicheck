# SPDX-License-Identifier: Apache-2.0
"""Keep exported DWARF types independently of the header declaration view."""

from collections.abc import Iterable

from ..model import Function, Variable
from ..model.dwarf_facts import (
    DwarfFunctionSignature,
    DwarfParameterSignature,
    DwarfVariableSignature,
)
from ..model.surface_facts import is_binary_exported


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
