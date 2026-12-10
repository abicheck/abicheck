# SPDX-License-Identifier: Apache-2.0
"""Source declarations exposed by a Fortran compiler module."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FortranIntegerParameter:
    name: str
    kind: int
    value: int


@dataclass(frozen=True, slots=True)
class FortranLogicalParameter:
    name: str
    kind: int
    value: bool


@dataclass(frozen=True, slots=True)
class FortranCallback:
    flavor: str
    arguments: tuple[FortranArgument | None, ...] = ()
    result_type: str = ""


@dataclass(frozen=True, slots=True)
class FortranArgument:
    type_spec: str
    rank: int | None
    attributes: tuple[str, ...] = ()
    array_shape: str = ""
    callback: FortranCallback | None = None


@dataclass(frozen=True, slots=True)
class FortranProcedure:
    name: str
    flavor: str
    arguments: tuple[str, ...]
    result_type: str = ""
    argument_details: tuple[FortranArgument | None, ...] = ()


@dataclass(frozen=True, slots=True)
class FortranMachineProcedure:
    """Compiler-emitted procedure type with ordered machine parameter slots."""

    name: str
    is_function: bool
    result_type: str
    arguments: tuple[str, ...]
    formal_optionality: tuple[tuple[str, bool], ...] = ()


@dataclass(frozen=True, slots=True)
class FortranGeneric:
    name: str
    specifics: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FortranComponent:
    name: str
    type_spec: str


@dataclass(frozen=True, slots=True)
class FortranRecordLayout:
    target: str
    byte_size: int
    offsets: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class FortranRecord:
    name: str
    components: tuple[FortranComponent, ...]
    layout: FortranRecordLayout | None = None


@dataclass(frozen=True, slots=True)
class FortranModule:
    name: str
    imports: tuple[str, ...]
    integer_parameters: tuple[FortranIntegerParameter, ...] = ()
    procedures: tuple[FortranProcedure, ...] = ()
    generics: tuple[FortranGeneric, ...] = ()
    records: tuple[FortranRecord, ...] = ()
    # None denotes missing operator evidence. A named operator with an empty
    # specifics tuple has a confirmed import but an unresolved provider.
    operators: tuple[FortranGeneric, ...] | None = None
    logical_parameters: tuple[FortranLogicalParameter, ...] = ()
    machine_procedures: tuple[FortranMachineProcedure, ...] = ()
