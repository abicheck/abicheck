# SPDX-License-Identifier: Apache-2.0
"""Source declarations exposed by a Fortran compiler module."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FortranIntegerParameter:
    name: str
    kind: int
    value: int


@dataclass(frozen=True, slots=True)
class FortranModule:
    name: str
    imports: tuple[str, ...]
    integer_parameters: tuple[FortranIntegerParameter, ...] = ()
