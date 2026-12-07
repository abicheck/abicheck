"""Concrete GCC 14.2 C++ standards, aliases and last-selector precedence."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations


@dataclass(frozen=True)
class Dialect:
    cplusplus: int
    strict: bool

    @property
    def char8(self) -> bool:
        return self.cplusplus >= 202002


_STANDARD_ALIASES = {
    199711: ("98", "03"),
    201103: ("11", "0x"),
    201402: ("14", "1y"),
    201703: ("17", "1z"),
    202002: ("20", "2a"),
    202302: ("23", "2b"),
    202400: ("26", "2c"),
}
DIALECTS = {
    f"-std={prefix}++{alias}": Dialect(version, prefix == "c")
    for version, aliases in _STANDARD_ALIASES.items()
    for prefix in ("c", "gnu")
    for alias in aliases
}
DIALECTS["-ansi"] = DIALECTS["-std=c++98"]
Profile = tuple[str, ...]
PROFILES = (
    (),
    *((flag,) for flag in DIALECTS),
    *permutations(DIALECTS, 2),
)


def active_dialect(profile: Profile) -> Dialect:
    return DIALECTS[profile[-1]] if profile else DIALECTS["-std=gnu++17"]


def profile_name(profile: Profile) -> str:
    return ",".join(flag.lstrip("-") for flag in profile) or "default"


def minimum_cover() -> dict[Profile, Profile]:
    """Keep one invocation per language version and strictness observation."""
    selected: dict[Dialect, Profile] = {}
    return {p: selected.setdefault(active_dialect(p), p) for p in PROFILES}
