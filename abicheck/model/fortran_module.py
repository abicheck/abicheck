# SPDX-License-Identifier: Apache-2.0
"""Named imports exposed by a Fortran compiler module."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FortranModule:
    name: str
    imports: tuple[str, ...]
