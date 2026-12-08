"""Bound GCC's ordered debug selectors and DWARF offset widths."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

LEVELS = {f"-g{level}": level for level in range(4)}
VERSIONS = {f"-gdwarf-{version}": version for version in range(2, 6)}
SELECTORS = ("-g", *LEVELS, "-gdwarf", *VERSIONS)
WIDTH_OPTIONS = ("-gdwarf32", "-gdwarf64")


def _orders(options: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options, 2))


@dataclass(frozen=True)
class DebugSettings:
    version: int
    level: int
    width: int


@dataclass(frozen=True)
class Profile:
    selectors: tuple[str, ...]
    width_options: tuple[str, ...]

    @property
    def name(self) -> str:
        return "--".join(
            "+".join(order) or "default"
            for order in (self.selectors, self.width_options)
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return (*self.selectors, *self.width_options)

    def settings(self, default_version: int) -> DebugSettings:
        version, level = default_version, 0
        for flag in self.selectors:
            level = LEVELS.get(flag, max(level, 2))
            version = VERSIONS.get(flag, version)
        width = 64 if self.width_options[-1:] == ("-gdwarf64",) else 32
        return DebugSettings(version, level, width)


PROFILES = tuple(
    Profile(*parts) for parts in product(_orders(SELECTORS), _orders(WIDTH_OPTIONS))
)


def minimum_cover(
    default_version: int = 5, *, artifacts_only: bool = False
) -> dict[Profile, Profile]:
    selected: dict[DebugSettings | None, Profile] = {}
    cover = {}
    for profile in PROFILES:
        settings = profile.settings(default_version)
        key = None if artifacts_only and not settings.level else settings
        cover[profile] = selected.setdefault(key, profile)
    return cover
