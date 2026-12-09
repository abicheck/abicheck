# SPDX-License-Identifier: Apache-2.0
"""Storage codec for Fortran module source declarations."""

from dataclasses import asdict
from typing import Any

from ..model.fortran_module import FortranIntegerParameter, FortranModule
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
    parameters = document.get("integer_parameters", ())
    if not isinstance(parameters, (list, tuple)):
        raise TypeError("invalid Fortran integer parameters")
    import_names = set(imports)
    observed: dict[str, FortranIntegerParameter] = {}
    for entry in parameters:
        if not isinstance(entry, dict):
            raise TypeError("invalid Fortran integer parameter")
        parameter, kind, value = (
            entry.get("name"),
            entry.get("kind"),
            entry.get("value"),
        )
        if (
            not isinstance(parameter, str)
            or parameter not in import_names
            or parameter in observed
            or type(kind) is not int
            or kind < 1
            or type(value) is not int
        ):
            raise TypeError("invalid Fortran integer parameter declaration")
        observed[parameter] = FortranIntegerParameter(parameter, kind, value)
    return FortranModule(
        name, tuple(sorted(import_names)), tuple(observed[k] for k in sorted(observed))
    )


def _encode(module: FortranModule) -> dict[str, Any]:
    document = asdict(module)
    if not module.integer_parameters:
        del document["integer_parameters"]
    return document


FORTRAN_MODULE: ExtensionFact[FortranModule] = ExtensionFact(
    name="abicheck.fortran_module",
    section="binary",
    semantics=ReaderSemantics.OPTIONAL,
    absent_reads_as="Fortran module names were not observed",
    owner="ADR-062",
    encode=_encode,
    decode=_decode,
)
