"""GCC ELF visibility and binding for an unannotated inline function and its static."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

INLINE = "_Z7storagev"
STATIC = "_ZZ7storagevE5value"


@dataclass(frozen=True)
class Profile:
    visibility: str
    hide_inlines: bool
    unique: bool
    optimize: bool

    @property
    def name(self) -> str:
        return f"{self.visibility}-inlines{int(self.hide_inlines)}-unique{int(self.unique)}-O{2 if self.optimize else 0}"

    def flags(self) -> tuple[str, ...]:
        return (
            f"-fvisibility={self.visibility}",
            "-fvisibility-inlines-hidden"
            if self.hide_inlines
            else "-fno-visibility-inlines-hidden",
            "-fgnu-unique" if self.unique else "-fno-gnu-unique",
            "-O2" if self.optimize else "-O0",
        )

    def exports(self) -> tuple[bool, str, str]:
        if self.visibility in ("hidden", "internal"):
            return False, "absent", "absent"
        return (
            not self.hide_inlines,
            "unique" if self.unique else "weak",
            self.visibility,
        )

    def shares_storage(self) -> tuple[bool, bool]:
        """Old provider local, then global. The replacement is always local."""
        externally_preemptible = self.visibility == "default"
        return externally_preemptible and self.unique, externally_preemptible


BASELINE = Profile("default", False, True, False)
PROFILES = tuple(
    Profile(*values)
    for values in product(
        ("default", "hidden", "internal", "protected"),
        (False, True),
        (False, True),
        (False, True),
    )
)


def minimum_cover(*, clients_only: bool = False) -> dict[Profile, Profile]:
    """Select one profile per distinct ELF or client observation."""
    observe = Profile.shares_storage if clients_only else Profile.exports
    representatives: dict[tuple[bool, str, str] | tuple[bool, bool], Profile] = {}
    for profile in PROFILES:
        representatives.setdefault(observe(profile), profile)
    return {profile: representatives[observe(profile)] for profile in PROFILES}
