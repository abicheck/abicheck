# SPDX-License-Identifier: Apache-2.0
"""A released C++ member with two GNU version bindings and a mutable default."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

WITNESSES = (
    "cxx-elf-default-version-switch",
    "cxx-elf-alias-retirement",
    "cxx-elf-node-retirement",
)
SYMBOL = "_ZNK6Reader4readEv"
VERSIONS = (1, 2)


@dataclass(frozen=True, slots=True)
class Provider:
    name: str
    default: int
    bindings: tuple[int, ...]
    nodes: tuple[int, ...]

    def outcome(self, version: int) -> tuple[str, int]:
        if version not in self.nodes:
            return "missing-node", 1
        if version not in self.bindings:
            return "missing-binding", 127
        return "value", 22 if version == 1 else 34


DUAL_1 = Provider("dual-default-1", 1, VERSIONS, VERSIONS)
DUAL_2 = Provider("dual-default-2", 2, VERSIONS, VERSIONS)
RELEASED = (DUAL_1, DUAL_2)
PROVIDERS = (
    *RELEASED,
    Provider("only-1-retained-node", 1, (1,), VERSIONS),
    Provider("only-1-removed-node", 1, (1,), (1,)),
    Provider("only-2-retained-node", 2, (2,), VERSIONS),
    Provider("only-2-removed-node", 2, (2,), (2,)),
)


def cases() -> tuple[tuple[Provider, Provider], ...]:
    return tuple(product(RELEASED, PROVIDERS))


def case_name(old: Provider, new: Provider) -> str:
    return f"{old.name}-to-{new.name}"


def representative(old: Provider, new: Provider) -> tuple[Provider, Provider]:
    if old == new:
        return DUAL_1, DUAL_1
    return (old if new in RELEASED else DUAL_1), new
