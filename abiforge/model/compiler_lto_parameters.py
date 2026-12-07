"""Bound the advertised LTO compression levels and link partition selectors."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

COMPRESSION = "-flto-compression-level="
PARTITION = "-flto-partition="
LEVELS = (None, *range(20))
PARTITIONS = ("1to1", "balanced", "max", "none", "one")
PARTITION_ORDERS = (
    (),
    *((mode,) for mode in PARTITIONS),
    *permutations(PARTITIONS, 2),
)
_LTRANS_INVOCATIONS = {"1to1": 3, "balanced": 1, "max": 6, "none": 0, "one": 1}


@dataclass(frozen=True)
class Profile:
    level: int | None
    partitions: tuple[str, ...]

    @property
    def name(self) -> str:
        level = "default" if self.level is None else str(self.level)
        partitions = "+".join(self.partitions) or "default"
        return f"{level}--{partitions}"

    @property
    def compile_argv(self) -> tuple[str, ...]:
        return () if self.level is None else (f"{COMPRESSION}{self.level}",)

    @property
    def link_argv(self) -> tuple[str, ...]:
        return tuple(f"{PARTITION}{mode}" for mode in self.partitions)

    @property
    def flags(self) -> tuple[str, ...]:
        return self.compile_argv + self.link_argv

    @property
    def ltrans_invocations(self) -> int:
        if "none" in self.partitions:
            return 0
        selected = self.partitions[-1] if self.partitions else "balanced"
        return _LTRANS_INVOCATIONS[selected]


PROFILES = tuple(Profile(*parts) for parts in product(LEVELS, PARTITION_ORDERS))


def minimum_cover(*, decoded: bool = False) -> dict[Profile, Profile]:
    """Preserve either exact stored objects or decoded IR, and the link phases."""
    selected: dict[tuple[int | None, int], Profile] = {}
    return {
        profile: selected.setdefault(
            (None if decoded else profile.level, profile.ltrans_invocations), profile
        )
        for profile in PROFILES
    }
