"""Bound GCC's DWARF type-unit and string controls with producer recording."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

DWARF_VERSIONS = (4, 5)
TYPE_OPTIONS = ("-fdebug-types-section", "-fno-debug-types-section")
STRING_OPTIONS = ("-fmerge-debug-strings", "-fno-merge-debug-strings")
RECORD_OPTIONS = ("-grecord-gcc-switches", "-gno-record-gcc-switches")


def _orders(options: tuple[str, str]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options))


@dataclass(frozen=True)
class Profile:
    version: int
    types: tuple[str, ...]
    strings: tuple[str, ...]
    recording: tuple[str, ...]

    @property
    def flags(self) -> tuple[str, ...]:
        return (f"-gdwarf-{self.version}", *self.types, *self.strings, *self.recording)

    @property
    def name(self) -> str:
        return "--".join(
            (
                f"dwarf{self.version}",
                *(
                    "+".join(order) or "default"
                    for order in (self.types, self.strings, self.recording)
                ),
            )
        )

    @property
    def type_units(self) -> bool:
        return self.types[-1:] == (TYPE_OPTIONS[0],)

    @property
    def merge_strings(self) -> bool:
        return self.strings[-1:] != (STRING_OPTIONS[1],)

    @property
    def record_switches(self) -> bool:
        return self.recording[-1:] != (RECORD_OPTIONS[1],)


PROFILES = tuple(
    Profile(*parts)
    for parts in product(
        DWARF_VERSIONS,
        _orders(TYPE_OPTIONS),
        _orders(STRING_OPTIONS),
        _orders(RECORD_OPTIONS),
    )
)


def minimum_cover(*, layout_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[object, ...], Profile] = {}
    cover = {}
    for profile in PROFILES:
        key: tuple[object, ...] = (
            profile.version,
            profile.type_units,
            profile.merge_strings,
        )
        if not layout_only:
            key += (
                profile.record_switches,
                profile.types[-1:] if profile.record_switches else (),
                profile.strings[-1:] if profile.record_switches else (),
            )
        cover[profile] = selected.setdefault(key, profile)
    return cover
