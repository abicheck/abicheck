# SPDX-License-Identifier: Apache-2.0
"""Keep exported callable types independently of the header declaration view."""

from collections.abc import Iterable

from ..model import Function
from ..model.dwarf_facts import DwarfFunctionSignature, DwarfParameterSignature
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
                    parameter.name, parameter.type, parameter.pointer_depth
                )
                for parameter in function.params
            ),
            function.is_variadic,
            function.is_virtual,
        )
        for function in functions
        if is_binary_exported(function)
    }
