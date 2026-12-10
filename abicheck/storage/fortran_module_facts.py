# SPDX-License-Identifier: Apache-2.0
"""Storage codec for Fortran module source declarations."""

import re
from dataclasses import asdict
from typing import Any

from ..model.fortran_module import (
    FortranArgument,
    FortranCallback,
    FortranComponent,
    FortranGeneric,
    FortranIntegerParameter,
    FortranLogicalParameter,
    FortranMachineProcedure,
    FortranModule,
    FortranProcedure,
    FortranRecord,
    FortranRecordLayout,
)
from .extension_fact_types import ExtensionFact, ReaderSemantics

__all__ = ["FORTRAN_MODULE"]

_OPERATOR_NAME = re.compile(
    r"operator\((?:[+*/<>=-]{1,2}|\.[a-z][a-z0-9_]{0,62}\.)\)|assignment\(=\)",
    re.ASCII,
)
_FORMAL_NAME = re.compile(r"[a-z][a-z0-9_]{0,62}", re.ASCII)


def _named_records(
    document: dict[str, Any], key: str, imports: set[str] | None
) -> dict[str, dict[str, Any]]:
    records = document.get(key, ())
    if not isinstance(records, (list, tuple)):
        raise TypeError(f"invalid Fortran module {key}")
    observed: dict[str, dict[str, Any]] = {}
    for entry in records:
        if not isinstance(entry, dict):
            raise TypeError(f"invalid Fortran module {key} entry")
        name = entry.get("name")
        if (
            not isinstance(name, str)
            or not name
            or (imports is not None and name not in imports)
            or name in observed
        ):
            raise TypeError(f"invalid Fortran module {key} name")
        observed[name] = entry
    return dict(sorted(observed.items()))


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)) or any(
        not isinstance(s, str) or not s for s in value
    ):
        raise TypeError("invalid Fortran module list of names")
    return tuple(value)


def _decode_machine_procedure(
    name: str, entry: dict[str, Any]
) -> FortranMachineProcedure:
    function, result, args = (
        entry.get("is_function"),
        entry.get("result_type"),
        entry.get("arguments"),
    )
    if (
        type(function) is not bool
        or not isinstance(result, str)
        or not isinstance(args, (list, tuple))
        or any(not isinstance(argument, str) for argument in args)
    ):
        raise TypeError("invalid Fortran machine procedure")
    optionality = entry.get("formal_optionality", ())
    if not isinstance(optionality, (tuple, list)) or len(optionality) > len(args):
        raise TypeError("invalid Intel Fortran formal optionality")
    flags: dict[str, bool] = {}
    for item in optionality:
        if (
            not isinstance(item, (tuple, list))
            or len(item) != 2
            or not isinstance(item[0], str)
            or not _FORMAL_NAME.fullmatch(item[0])
            or type(item[1]) is not bool
            or item[0] in flags
        ):
            raise TypeError("invalid Intel Fortran optional formal")
        flags[item[0]] = item[1]
    return FortranMachineProcedure(
        name, function, result, tuple(args), tuple(sorted(flags.items()))
    )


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


def _decode_record_layout(value: Any) -> FortranRecordLayout | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError("invalid Fortran record layout")
    target, size, offsets = (
        value.get("target"),
        value.get("byte_size"),
        value.get("offsets"),
    )
    if (
        not isinstance(target, str)
        or not target
        or type(size) is not int
        or size < 0
        or not isinstance(offsets, (list, tuple))
    ):
        raise TypeError("invalid Fortran record size or target")
    positions = {}
    for field in offsets:
        if not isinstance(field, (list, tuple)) or len(field) != 2:
            raise TypeError("invalid Fortran record field offset")
        name, offset = field
        if (
            not isinstance(name, str)
            or not name
            or name in positions
            or type(offset) is not int
            or not 0 <= offset <= size
        ):
            raise TypeError("invalid Fortran record field offset")
        positions[name] = offset
    return FortranRecordLayout(target, size, tuple(sorted(positions.items())))


def _decode_record(name: str, document: dict[str, Any]) -> FortranRecord:
    raw = document.get("components")
    if not isinstance(raw, (list, tuple)):
        raise TypeError("invalid Fortran record components")
    components = {}
    for item in raw:
        if not isinstance(item, dict):
            raise TypeError("invalid Fortran record component")
        label, spec = item.get("name"), item.get("type_spec")
        if (
            not isinstance(label, str)
            or not label
            or label in components
            or not isinstance(spec, str)
        ):
            raise TypeError("invalid Fortran record component")
        components[label] = FortranComponent(label, spec)
    return FortranRecord(
        name, tuple(components.values()), _decode_record_layout(document.get("layout"))
    )


def _decode_operators(document: dict[str, Any]) -> tuple[FortranGeneric, ...] | None:
    if document.get("operators") is None:
        return None
    operators = []
    for name, entry in _named_records(document, "operators", None).items():
        specifics = _string_tuple(entry.get("specifics"))
        if not _OPERATOR_NAME.fullmatch(name) or not specifics:
            raise TypeError("invalid Fortran operator interface")
        operators.append(FortranGeneric(name, tuple(sorted(specifics))))
    return tuple(operators)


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
    integer_names = {integer.name for integer in integers}
    logicals = []
    for parameter, entry in _named_records(
        document, "logical_parameters", import_names
    ).items():
        kind, value = entry.get("kind"), entry.get("value")
        if type(kind) is not int or kind < 1 or type(value) is not bool:
            raise TypeError("invalid Fortran logical parameter declaration")
        if parameter in integer_names:
            raise TypeError("conflicting Fortran parameter types")
        logicals.append(FortranLogicalParameter(parameter, kind, value))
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
        name,
        tuple(sorted(import_names)),
        tuple(integers),
        tuple(procedures),
        generics,
        tuple(
            _decode_record(name, entry)
            for name, entry in _named_records(document, "records", import_names).items()
        ),
        _decode_operators(document),
        tuple(logicals),
        tuple(
            _decode_machine_procedure(name, entry)
            for name, entry in _named_records(
                document, "machine_procedures", import_names
            ).items()
        ),
    )


def _encode(module: FortranModule) -> dict[str, Any]:
    document = asdict(module)
    if document["operators"] is None:
        del document["operators"]
    for field in (
        "integer_parameters",
        "logical_parameters",
        "machine_procedures",
        "procedures",
        "generics",
        "records",
    ):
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
    for procedure in document.get("machine_procedures", ()):
        if not procedure["formal_optionality"]:
            del procedure["formal_optionality"]
    for record in document.get("records", ()):
        if record["layout"] is None:
            del record["layout"]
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
