# SPDX-License-Identifier: Apache-2.0
"""Storage codec for Fortran module source declarations."""

from dataclasses import asdict
from typing import Any

from ..model.fortran_module import (
    FortranArgument,
    FortranCallback,
    FortranGeneric,
    FortranIntegerParameter,
    FortranModule,
    FortranProcedure,
)
from .extension_fact_types import ExtensionFact, ReaderSemantics


def _named_records(
    document: dict[str, Any], key: str, imports: set[str]
) -> dict[str, dict[str, Any]]:
    records = document.get(key, ())
    if not isinstance(records, (list, tuple)):
        raise TypeError(f"invalid Fortran module {key}")
    observed: dict[str, dict[str, Any]] = {}
    for entry in records:
        if not isinstance(entry, dict):
            raise TypeError(f"invalid Fortran module {key} entry")
        name = entry.get("name")
        if not isinstance(name, str) or name not in imports or name in observed:
            raise TypeError(f"invalid Fortran module {key} name")
        observed[name] = entry
    return dict(sorted(observed.items()))


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or any(
        not isinstance(s, str) or not s for s in value
    ):
        raise TypeError("invalid Fortran module list of names")
    return tuple(value)


def _decode_callback(value: Any) -> FortranCallback | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError("invalid Fortran callback interface")
    flavor, arguments, result = (
        value.get("flavor"),
        value.get("arguments"),
        value.get("result_type", ""),
    )
    if (
        flavor not in ("function", "subroutine", "implicit")
        or not isinstance(result, str)
        or not isinstance(arguments, (list, tuple))
        or (flavor == "implicit" and arguments)
    ):
        raise TypeError("invalid Fortran callback signature")
    return FortranCallback(
        flavor,
        tuple(_decode_argument(item, include_callback=False) for item in arguments),
        result,
    )


def _decode_argument(
    value: Any, *, include_callback: bool = True
) -> FortranArgument | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError("invalid Fortran formal argument")
    spec, rank, shape = (
        value.get("type_spec"),
        value.get("rank"),
        value.get("array_shape", ""),
    )
    if (
        not isinstance(spec, str)
        or not isinstance(shape, str)
        or (rank is not None and type(rank) is not int)
    ):
        raise TypeError("invalid Fortran formal argument type or rank")
    return FortranArgument(
        spec,
        rank,
        _string_tuple(value.get("attributes", ())),
        shape,
        _decode_callback(value.get("callback")) if include_callback else None,
    )


def _decode(document: Any) -> FortranModule:
    if not isinstance(document, dict):
        raise TypeError("invalid Fortran module inventory")
    name = document.get("name")
    imports = _string_tuple(document.get("imports"))
    import_names = set(imports)
    if not isinstance(name, str) or not name or len(import_names) != len(imports):
        raise TypeError("invalid Fortran module name or imports")
    integers = []
    for parameter, entry in _named_records(
        document, "integer_parameters", import_names
    ).items():
        kind, value = entry.get("kind"), entry.get("value")
        if type(kind) is not int or kind < 1 or type(value) is not int:
            raise TypeError("invalid Fortran integer parameter declaration")
        integers.append(FortranIntegerParameter(parameter, kind, value))
    procedures = []
    for procedure, entry in _named_records(
        document, "procedures", import_names
    ).items():
        flavor, result = entry.get("flavor"), entry.get("result_type", "")
        if flavor not in ("function", "subroutine") or not isinstance(result, str):
            raise TypeError("invalid Fortran procedure declaration")
        arguments = _string_tuple(entry.get("arguments"))
        details = entry.get("argument_details", ())
        if not isinstance(details, (list, tuple)) or (
            details and len(details) != len(arguments)
        ):
            raise TypeError("invalid Fortran procedure argument details")
        procedures.append(
            FortranProcedure(
                procedure,
                flavor,
                arguments,
                result,
                tuple(map(_decode_argument, details)),
            )
        )
    generics = tuple(
        FortranGeneric(generic, tuple(sorted(_string_tuple(entry.get("specifics")))))
        for generic, entry in _named_records(document, "generics", import_names).items()
    )
    return FortranModule(
        name, tuple(sorted(import_names)), tuple(integers), tuple(procedures), generics
    )


def _encode(module: FortranModule) -> dict[str, Any]:
    document = asdict(module)
    for field in ("integer_parameters", "procedures", "generics"):
        if not document[field]:
            del document[field]
    for procedure in document.get("procedures", ()):
        arguments = procedure["argument_details"]
        if not arguments:
            del procedure["argument_details"]
        for argument in arguments:
            if argument is None:
                continue
            if argument["callback"] is None:
                del argument["callback"]
            else:
                for item in argument["callback"]["arguments"]:
                    if item is not None and item["callback"] is None:
                        del item["callback"]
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
