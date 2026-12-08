"""Ordered GCC macro inputs and diagnostic promotion for a bounded C++ fixture."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

DEFINE_ONE = "-DABI_LEVEL"
DEFINE_TWO = "-DABI_LEVEL=2"
UNDEFINE = "-UABI_LEVEL"
MACRO_FILE = "-imacros"
FORCE_INCLUDE = "-include"
WARNINGS_AS_ERRORS = "-Werror"
_DEFINITIONS = {DEFINE_ONE: 1, DEFINE_TWO: 2, UNDEFINE: 0}
_OPTIONS = (*_DEFINITIONS, MACRO_FILE, FORCE_INCLUDE)


@dataclass(frozen=True)
class Outcome:
    level: int
    included_level: int | None
    diagnostic: str | None


@dataclass(frozen=True)
class Profile:
    options: tuple[str, ...]
    promote: bool = False

    @property
    def flags(self) -> tuple[str, ...]:
        return (*self.options, WARNINGS_AS_ERRORS) if self.promote else self.options

    @property
    def name(self) -> str:
        return "+".join(flag.removeprefix("-") for flag in self.flags) or "default"

    def outcome(self) -> Outcome:
        level = 0
        redefined = False
        for option in self.options:
            if option in _DEFINITIONS:
                next_level = _DEFINITIONS[option]
                redefined |= bool(level and next_level)
                level = next_level
        # GCC processes macro files before forced includes and after all -D/-U.
        if MACRO_FILE in self.options:
            level = 3
        diagnostic = ("error" if self.promote else "warning") if redefined else None
        return (
            Outcome(4, level, diagnostic)
            if FORCE_INCLUDE in self.options
            else Outcome(level, None, diagnostic)
        )


PROFILES = tuple(
    Profile(order, promote)
    for promote in (False, True)
    for size in range(len(_OPTIONS) + 1)
    for order in permutations(_OPTIONS, size)
)


def minimum_cover() -> dict[Profile, Profile]:
    """Choose one representative for each expected macro and diagnostic outcome."""
    selected: dict[Outcome, Profile] = {}
    return {
        profile: selected.setdefault(profile.outcome(), profile) for profile in PROFILES
    }
