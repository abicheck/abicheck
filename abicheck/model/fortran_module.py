# SPDX-License-Identifier: Apache-2.0
"""Compiler-confirmed named imports of a Fortran module."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FortranModule:
    name: str
    imports: tuple[str, ...]
