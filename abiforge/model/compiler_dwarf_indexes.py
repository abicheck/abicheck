"""Bound GCC DWARF name indexes, strict mode, and DIE descriptions."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

VERSIONS = (2, 3, 4, 5)
INDEX_OPTIONS = ("-gpubnames", "-ggnu-pubnames", "-gno-pubnames")
STRICT_OPTIONS = ("-gstrict-dwarf", "-gno-strict-dwarf")
DESCRIPTION_OPTIONS = ("-gdescribe-dies", "-gno-describe-dies")


def _orders(options: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in options), *permutations(options, 2))


@dataclass(frozen=True)
class Profile:
    version: int
    index_options: tuple[str, ...]
    strict_options: tuple[str, ...]
    description_options: tuple[str, ...]

    @property
    def name(self) -> str:
        return "--".join(
            (
                f"dwarf{self.version}",
                *(
                    "+".join(order) or "default"
                    for order in (
                        self.index_options,
                        self.strict_options,
                        self.description_options,
                    )
                ),
            )
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return (
            f"-gdwarf-{self.version}",
            *self.index_options,
            *self.strict_options,
            *self.description_options,
        )

    @property
    def index_option(self) -> str | None:
        return self.index_options[-1] if self.index_options else None

    @property
    def index_kind(self) -> str | None:
        return {"-gpubnames": "standard", "-ggnu-pubnames": "gnu"}.get(
            self.index_option or ""
        )

    @property
    def strict(self) -> bool:
        return self.strict_options[-1:] == (STRICT_OPTIONS[0],)

    @property
    def describe(self) -> bool:
        return self.description_options[-1:] == (DESCRIPTION_OPTIONS[0],)

    @property
    def macro_section(self) -> str:
        return ".debug_macinfo" if self.strict and self.version < 5 else ".debug_macro"

    @property
    def emits_description(self) -> bool:
        return self.describe and (not self.strict or self.version >= 3)


PROFILES = tuple(
    Profile(*parts)
    for parts in product(
        VERSIONS,
        _orders(INDEX_OPTIONS),
        _orders(STRICT_OPTIONS),
        _orders(DESCRIPTION_OPTIONS),
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[int, str | None, bool, bool], Profile] = {}
    return {
        profile: selected.setdefault(
            (
                profile.version,
                profile.index_kind if artifacts_only else profile.index_option,
                profile.strict and (not artifacts_only or profile.version < 5),
                profile.emits_description if artifacts_only else profile.describe,
            ),
            profile,
        )
        for profile in PROFILES
    }
