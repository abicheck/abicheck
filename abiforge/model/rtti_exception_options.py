"""GCC RTTI and exception options for one explicitly exported polymorphic class."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product


@dataclass(frozen=True)
class RuntimeProfile:
    rtti: bool
    exceptions: bool
    visibility: str = "default"
    optimization: str = "O0"

    @property
    def name(self) -> str:
        return f"rtti{int(self.rtti)}-eh{int(self.exceptions)}-{self.visibility}-{self.optimization}"

    def flags(self) -> tuple[str, ...]:
        return (
            "-frtti" if self.rtti else "-fno-rtti",
            "-fexceptions" if self.exceptions else "-fno-exceptions",
            f"-fvisibility={self.visibility}",
            f"-{self.optimization}",
        )

    def abi(self) -> tuple[bool, bool, bool]:
        """Typeinfo export, vtable typeinfo pointer, and throwing the public type."""
        return (self.rtti or self.exceptions, self.rtti, self.exceptions)


PROFILES = tuple(
    RuntimeProfile(rtti, exceptions, visibility, optimization)
    for rtti, exceptions, visibility, optimization in product(
        (True, False), (True, False), ("default", "hidden"), ("O0", "O2")
    )
)
BASELINE = RuntimeProfile(rtti=True, exceptions=True)


def minimum_cover() -> dict[RuntimeProfile, RuntimeProfile]:
    """The four joint observations each require their own provider build."""
    by_abi: dict[tuple[bool, bool, bool], RuntimeProfile] = {}
    for profile in PROFILES:
        by_abi.setdefault(profile.abi(), profile)
    return {profile: by_abi[profile.abi()] for profile in PROFILES}
