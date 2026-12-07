"""Published GCC 14.2 ABI version selectors for the vector symbol fixture."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from abiforge.model.compiler_option_interactions import VECTOR_SYMBOLS


@dataclass(frozen=True)
class VersionProfile:
    primary: int | None
    compatibility: int | None
    warning: int | None = None

    @property
    def name(self) -> str:
        return f"abi-{self.primary}-compat-{self.compatibility}-warning-{self.warning}"

    def flags(self) -> tuple[str, ...]:
        return tuple(
            f"{flag}={value}"
            for flag, value in (
                ("-fabi-version", self.primary),
                ("-fabi-compat-version", self.compatibility),
                ("-Wabi", self.warning),
            )
            if value is not None
        )

    def symbol_key(self) -> tuple[str, tuple[str, ...]]:
        # ABI version zero means the compiler's current ABI. With no explicit
        # compatibility choice, -Wabi= supplies the version. Otherwise the
        # compatibility default is 13 for current ABI and 0 for explicit ABI.
        compat = self.compatibility
        if compat is None:
            compat = self.warning
        if compat is None:
            compat = 13 if self.primary in (None, 0) else 0
        # GCC 14.2 rejects primary version 1 and falls back to 2 for an
        # explicit compatibility version 1. Valid legacy versions are 2, 3.
        primary = VECTOR_SYMBOLS[3 if self.primary in (2, 3) else 4]
        alias = VECTOR_SYMBOLS[3 if compat in (1, 2, 3) else 4]
        return primary, tuple(sorted({primary, alias}))


PRIMARY_VALUES = (None, 0, *range(2, 20))
COMPATIBILITY_VALUES = (None, *range(20))
PROFILES = tuple(
    VersionProfile(primary, compatibility, warning)
    for primary, compatibility, warning in product(
        PRIMARY_VALUES, COMPATIBILITY_VALUES, (None, 2, 4)
    )
)
REPRESENTATIVES = tuple(VersionProfile(p, c) for p, c in product((3, 4), repeat=2))


def byte_cover() -> dict[VersionProfile, VersionProfile]:
    by_key = {profile.symbol_key(): profile for profile in REPRESENTATIVES}
    if len(by_key) != len(REPRESENTATIVES) or set(by_key) != {
        p.symbol_key() for p in PROFILES
    }:
        raise ValueError(
            "the selected profiles must cover every primary/export combination"
        )
    return {profile: by_key[profile.symbol_key()] for profile in PROFILES}
