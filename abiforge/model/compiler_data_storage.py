"""Bounded GCC language selection, common definitions and zero placement."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

COMMON = "-fcommon"
NO_COMMON = "-fno-common"
ZERO_IN_BSS = "-fzero-initialized-in-bss"
ZERO_IN_DATA = "-fno-zero-initialized-in-bss"
_LANGUAGES = ("c", "c++")
COMMON_ORDERS = ((), (COMMON,), (NO_COMMON,), (COMMON, NO_COMMON), (NO_COMMON, COMMON))
ZERO_ORDERS = (
    (),
    (ZERO_IN_BSS,),
    (ZERO_IN_DATA,),
    (ZERO_IN_BSS, ZERO_IN_DATA),
    (ZERO_IN_DATA, ZERO_IN_BSS),
)
LANGUAGE_ORDERS = tuple(
    order for size in (1, 2) for order in permutations(_LANGUAGES, size)
)
DEFINITIONS = {"tentative": None, "zero": 0, "nonzero": 41}


@dataclass(frozen=True)
class Profile:
    languages: tuple[str, ...]
    common_flags: tuple[str, ...]
    zero_flags: tuple[str, ...]

    @property
    def name(self) -> str:
        return "--".join(
            ("+".join(self.languages),)
            + tuple(
                "+".join(flag.removeprefix("-") for flag in order) or "default"
                for order in (self.common_flags, self.zero_flags)
            )
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return (
            *(f"-x {language}" for language in self.languages),
            *self.common_flags,
            *self.zero_flags,
        )

    @property
    def argv(self) -> tuple[str, ...]:
        return (
            *(arg for language in self.languages for arg in ("-x", language)),
            *self.common_flags,
            *self.zero_flags,
        )

    @property
    def is_cxx(self) -> bool:
        return self.languages[-1] == "c++"

    @property
    def uses_common(self) -> bool:
        return (
            not self.is_cxx
            and bool(self.common_flags)
            and self.common_flags[-1] == COMMON
        )

    @property
    def zero_section(self) -> str:
        return (
            ".data"
            if self.zero_flags and self.zero_flags[-1] == ZERO_IN_DATA
            else ".bss"
        )

    def object_section(self, initializer: int | None) -> str:
        if initializer is None:
            return "SHN_COMMON" if self.uses_common else ".bss"
        return self.zero_section if initializer == 0 else ".data"


PROFILES = tuple(
    Profile(*args) for args in product(LANGUAGE_ORDERS, COMMON_ORDERS, ZERO_ORDERS)
)


def minimum_cover() -> dict[Profile, Profile]:
    """Preserve language selection, storage placement and link acceptance."""
    selected: dict[tuple[bool, bool, str], Profile] = {}
    return {
        profile: selected.setdefault(
            (profile.is_cxx, profile.uses_common, profile.zero_section), profile
        )
        for profile in PROFILES
    }
