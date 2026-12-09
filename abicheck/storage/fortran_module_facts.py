# SPDX-License-Identifier: Apache-2.0
"""Storage codec for compiler-confirmed Fortran module imports."""

from dataclasses import asdict
from typing import Any

from ..model.fortran_module import FortranModule
from .extension_fact_types import ExtensionFact, ReaderSemantics


def _decode(document: Any) -> FortranModule:
    if not isinstance(document, dict):
        raise TypeError("invalid Fortran module inventory")
    name, imports = document.get("name"), document.get("imports")
    if (
        not isinstance(name, str)
        or not name
        or not isinstance(imports, (list, tuple))
        or any(not isinstance(entry, str) or not entry for entry in imports)
        or len(set(imports)) != len(imports)
    ):
        raise TypeError("invalid Fortran module name or imports")
    return FortranModule(name, tuple(sorted(imports)))


FORTRAN_MODULE: ExtensionFact[FortranModule] = ExtensionFact(
    name="abicheck.fortran_module",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="Fortran module names were not observed",
    owner="ADR-062",
    encode=asdict,
    decode=_decode,
)
