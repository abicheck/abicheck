# SPDX-License-Identifier: Apache-2.0
"""Optional import visibility keyed by a resolved C-linkage symbol."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from ..model.declarations import Function
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "MODULE_FUNCTION_EXPORTS",
    "ModuleExports",
    "capture_module_exports",
    "restore_module_exports",
]

ModuleExports = dict[str, tuple[str, bool]]


def _validate(value: Any) -> ModuleExports:
    if not isinstance(value, dict):
        raise TypeError("expected a map of C-linkage symbols to module exports")
    result = {}
    for symbol, row in value.items():
        if (
            not isinstance(symbol, str)
            or not symbol
            or not isinstance(row, (tuple, list))
            or len(row) != 2
            or not isinstance(row[0], str)
            or not row[0]
            or type(row[1]) is not bool
        ):
            raise TypeError("expected a symbol, module name and Boolean export state")
        result[symbol] = (row[0], row[1])
    return result


MODULE_FUNCTION_EXPORTS: ExtensionFact[ModuleExports] = ExtensionFact(
    name="abicheck.module_function_exports",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="no direct module import visibility was established",
    owner="ADR-062",
    encode=_validate,
    decode=_validate,
)


def capture_module_exports(functions: Iterable[Function]) -> ModuleExports:
    rows: ModuleExports = {}
    conflicts: set[str] = set()
    for fn in functions:
        if fn.is_extern_c and fn.mangled and fn.module_export is not None:
            if rows.setdefault(fn.mangled, fn.module_export) != fn.module_export:
                conflicts.add(fn.mangled)
    return {symbol: row for symbol, row in rows.items() if symbol not in conflicts}


def restore_module_exports(
    functions: Iterable[Function], rows: Mapping[str, tuple[str, bool]]
) -> None:
    for fn in functions:
        if fn.is_extern_c:
            fn.module_export = rows.get(fn.mangled)
