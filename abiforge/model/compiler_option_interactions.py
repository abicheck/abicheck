"""Finite GCC vector-mangling model for a stripped ELF and frozen-client campaign."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

# GCC ABI version 4 switched to the standard vector mangling. A different
# compatibility version can add a strong alias on ELF. The fixture uses an
# unannotated function, so hidden visibility hides both names.
VECTOR_SYMBOLS = {3: "_Z5probeU8__vectori", 4: "_Z5probeDv4_i"}


@dataclass(frozen=True)
class Profile:
    abi: int
    compatibility: int
    visibility: str = "default"
    optimization: str = "O0"

    @property
    def name(self) -> str:
        return f"{self.abi}-{self.compatibility}-{self.visibility}-{self.optimization}"

    def flags(self) -> tuple[str, ...]:
        return (
            f"-fabi-version={self.abi}",
            f"-fabi-compat-version={self.compatibility}",
            f"-fvisibility={self.visibility}",
            f"-{self.optimization}",
        )

    def vector_exports(self) -> tuple[str, ...]:
        if self.visibility == "hidden":
            return ()
        return tuple(
            sorted({VECTOR_SYMBOLS[self.abi], VECTOR_SYMBOLS[self.compatibility]})
        )


BASELINES = (Profile(3, 3), Profile(4, 4))
PROFILES = tuple(
    Profile(abi, compatibility, visibility, optimization)
    for abi, compatibility, visibility, optimization in product(
        VECTOR_SYMBOLS, VECTOR_SYMBOLS, ("default", "hidden"), ("O0", "O2")
    )
)
# Use the ABI-4 provider with an ABI-3 alias so a single visibility change
# demonstrates that both exports disappear, and a single compatibility change
# demonstrates that only the alias disappears.
REPRESENTATIVES = (*BASELINES, Profile(4, 3), Profile(4, 3, "hidden"))


def minimum_cover() -> dict[Profile, Profile]:
    """One witness per export set, which is itself a required observation."""
    by_exports = {profile.vector_exports(): profile for profile in REPRESENTATIVES}
    if len(by_exports) != len(REPRESENTATIVES) or not set(REPRESENTATIVES) <= set(
        PROFILES
    ):
        raise ValueError("representatives must be distinct in-domain witnesses")
    if set(by_exports) != {profile.vector_exports() for profile in PROFILES}:
        raise ValueError("representatives must cover every modeled export set")
    return {profile: by_exports[profile.vector_exports()] for profile in PROFILES}
