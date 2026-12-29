# SPDX-License-Identifier: Apache-2.0
"""Replacement topology for a C++ TLS hook with GNU edge versions."""

from __future__ import annotations

from dataclasses import dataclass

WITNESSES = ("elf-tls-hook-version-binding", "elf-tls-hook-version-node")
VERSIONS = (1, 2)


@dataclass(frozen=True, slots=True)
class Provider:
    name: str
    default: int
    bindings: tuple[int, ...]
    nodes: tuple[int, ...]

    @property
    def required_exit(self) -> int:
        if 1 not in self.nodes:
            return 1
        return 0 if 1 in self.bindings else 127

    @property
    def weak_first(self) -> int | None:
        if 1 not in self.nodes:
            return None
        return 83 if 1 in self.bindings else 0

    @property
    def default_first(self) -> int:
        return 83 if self.default == 1 else 97


RELEASED = Provider("released-default", 1, VERSIONS, VERSIONS)
PROVIDERS = (
    RELEASED,
    Provider("new-default-retained", 2, VERSIONS, VERSIONS),
    Provider("legacy-binding-removed", 2, (2,), VERSIONS),
    Provider("legacy-node-removed", 2, (2,), (2,)),
)
