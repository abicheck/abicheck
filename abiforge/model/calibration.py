# SPDX-License-Identifier: Apache-2.0
"""Independent contract for paired Linux release pilots."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from abiforge.model.finding import EntityClaim


@dataclass(frozen=True)
class Source:
    header: str
    implementation: str
    is_cxx: bool = False


@dataclass(frozen=True)
class Pair:
    old: Source
    new: Source
    claim: EntityClaim
    witness: Callable[[Path, Path], str]
    extra: tuple[EntityClaim, ...] = ()

    @property
    def claims(self) -> tuple[EntityClaim, ...]:
        return (self.claim, *self.extra)
