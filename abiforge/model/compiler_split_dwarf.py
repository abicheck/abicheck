"""Bound GCC split-debug and compression choices on native ELF."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

DWARF_VERSIONS = (4, 5)
SPLIT_OPTIONS = ("-gsplit-dwarf", "-gno-split-dwarf")
COMPRESSION_OPTIONS = (
    "-gz",
    "-gno-z",
    "-gz=none",
    "-gz=zlib",
    "-gz=zlib-gnu",
    "-gz=zstd",
)


def _orders(options: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((option,) for option in options), *permutations(options, 2))


@dataclass(frozen=True)
class Profile:
    version: int
    split_flags: tuple[str, ...]
    compression_flags: tuple[str, ...]

    @property
    def flags(self) -> tuple[str, ...]:
        return (f"-gdwarf-{self.version}", *self.split_flags, *self.compression_flags)

    @property
    def name(self) -> str:
        split = "+".join(self.split_flags) or "default"
        compression = "+".join(self.compression_flags) or "default"
        return f"dwarf{self.version}--{split}--{compression}"

    @property
    def split(self) -> bool:
        return self.split_flags[-1:] == (SPLIT_OPTIONS[0],)

    @property
    def compression_route(self) -> tuple[str, ...]:
        bare_zlib = "-gz" in self.compression_flags and self.compression_flags[-1:] != (
            "-gno-z",
        )
        return (
            *(("zlib",) if bare_zlib or "-gz=zlib" in self.compression_flags else ()),
            *(("none",) if "-gz=none" in self.compression_flags else ()),
            *(("zstd",) if "-gz=zstd" in self.compression_flags else ()),
        )

    @property
    def effective_compression(self) -> str:
        route = self.compression_route
        return route[-1] if route else "none"


PROFILES = tuple(
    Profile(*parts)
    for parts in product(
        DWARF_VERSIONS, _orders(SPLIT_OPTIONS), _orders(COMPRESSION_OPTIONS)
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[int, bool, str | tuple[str, ...]], Profile] = {}
    return {
        profile: selected.setdefault(
            (
                profile.version,
                profile.split,
                profile.effective_compression
                if artifacts_only
                else profile.compression_route,
            ),
            profile,
        )
        for profile in PROFILES
    }
