# SPDX-License-Identifier: Apache-2.0
"""Finite storage profiles for one exported object on SysV AMD64."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = ("elf-tls-storage-kind", "elf-tls-symbol-size", "elf-tls-object-alignment")


@dataclass(frozen=True, slots=True)
class Storage:
    tls: bool
    extent: int
    alignment: int

    @property
    def name(self) -> str:
        return f"{'tls' if self.tls else 'object'}-{self.extent}-{self.alignment}"

    @property
    def observations(self) -> tuple[int, int, int]:
        return int(self.tls), self.extent, 0 if self.alignment == 64 else 16

    def findings(self, *, headers: bool) -> set[str]:
        kinds = set()
        if not self.tls:
            kinds.add("symbol_type_changed")
        if self.extent != RELEASED.extent:
            kinds.add("symbol_size_changed")
            if self.tls:
                kinds.add("tls_var_size_changed")
            if headers:
                kinds.add("var_type_changed")
        if self.alignment != RELEASED.alignment:
            kinds.add("exported_object_alignment_reduced")
            if headers:
                kinds.add("var_alignment_changed")
        return kinds


RELEASED = Storage(True, 64, 64)
PROFILES = tuple(Storage(*axes) for axes in product((True, False), (64, 32), (64, 16)))
