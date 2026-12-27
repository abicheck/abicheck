# SPDX-License-Identifier: Apache-2.0
"""The language linkage a C++ reading of the header gave each C-named function."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..model.declarations import Function
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = [
    "DECLARED_LANGUAGE_LINKAGE",
    "capture_declared_linkage",
    "restore_declared_linkage",
]

_Rows = dict[str, bool]


def _validate(value: Any) -> _Rows:
    if not isinstance(value, dict) or not all(
        isinstance(symbol, str) and symbol and type(is_c) is bool
        for symbol, is_c in value.items()
    ):
        raise TypeError("expected a map of linker symbols to Booleans")
    return dict(value)


#: ``Function.declared_extern_c`` by symbol: whether the header declares the
#: function with C linkage. Only functions recorded under their C name and read
#: as C++ have a row.
DECLARED_LANGUAGE_LINKAGE: ExtensionFact[_Rows] = ExtensionFact(
    name="abicheck.declared_language_linkage",
    section="declarations",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="no function's declared language linkage is known",
    owner="ADR-062",
    encode=_validate,
    decode=_validate,
)


def capture_declared_linkage(functions: Iterable[Function]) -> _Rows:
    rows: _Rows = {}
    conflicts: set[str] = set()
    for fn in functions:
        if fn.mangled and (is_c := fn.declared_extern_c) is not None:
            if rows.setdefault(fn.mangled, is_c) is not is_c:
                conflicts.add(fn.mangled)
    return {symbol: is_c for symbol, is_c in rows.items() if symbol not in conflicts}


def restore_declared_linkage(functions: Iterable[Function], rows: _Rows) -> None:
    for fn in functions:
        fn.declared_extern_c = rows.get(fn.mangled)
