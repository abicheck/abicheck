"""Bounded GCC Make-rule options with one local, one system, and one generated header."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

TARGET = "extra.o"
QUOTED_TARGET = "space #$target.o"
MODES = ("-M", "-MM", "-MD", "-MMD")
DECORATIONS = ("-MG", "-MP", "-MT", "-MQ")


@dataclass(frozen=True)
class Profile:
    mode: str
    decorations: tuple[str, ...]

    @property
    def flags(self) -> tuple[str, ...]:
        return self.mode, *self.decorations

    @property
    def name(self) -> str:
        return "+".join(flag.removeprefix("-") for flag in self.flags)

    @property
    def links(self) -> bool:
        return self.mode in ("-MD", "-MMD")

    @property
    def rejected(self) -> bool:
        return self.links and "-MG" in self.decorations


PROFILES = tuple(
    Profile(mode, order)
    for mode in MODES
    for size in range(len(DECORATIONS) + 1)
    for order in permutations(DECORATIONS, size)
)


def minimum_cover() -> dict[Profile, Profile]:
    """Cover each mode and decoration set, merging driver rejections."""
    representatives: dict[tuple[str, frozenset[str]] | None, Profile] = {}
    cover = {}
    for profile in PROFILES:
        key = (
            None if profile.rejected else (profile.mode, frozenset(profile.decorations))
        )
        cover[profile] = representatives.setdefault(key, profile)
    return cover
