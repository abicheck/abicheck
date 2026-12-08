"""Bounded GCC header roots and native linker archive selection."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

DRIVER_ROOT = "driver-root"
HEADER_ROOT = "header-root"
HOST_ROOT = "host-root"
DRIVER_FLAG = f"--sysroot={DRIVER_ROOT}"
HEADER_FLAG = "-isysroot"
NO_STANDARD = "-nostdinc"
EXPLICIT_DIR = "abiforge-sysroot-fixture-include"
EXPLICIT_EQUALS = f"-I=/{EXPLICIT_DIR}"
EXPLICIT_VARIABLE = f"-I$SYSROOT/{EXPLICIT_DIR}"
_OPTIONS = (DRIVER_FLAG, HEADER_FLAG, NO_STANDARD, EXPLICIT_EQUALS, EXPLICIT_VARIABLE)
Profile = tuple[str, ...]
PROFILES = tuple(
    order for size in range(len(_OPTIONS) + 1) for order in permutations(_OPTIONS, size)
)


@dataclass(frozen=True)
class HeaderSearch:
    directory: str | None
    diagnostic: str | None = None


def profile_name(profile: Profile) -> str:
    # The two -I spellings contain slash-prefixed operands.
    labels = {EXPLICIT_EQUALS: "I-equals", EXPLICIT_VARIABLE: "I-SYSROOT"}
    return "+".join(labels.get(flag, flag.lstrip("-")) for flag in profile) or "default"


def linker_root(profile: Profile) -> str:
    return DRIVER_ROOT if DRIVER_FLAG in profile else HOST_ROOT


def header_search(profile: Profile, *, explicit_present: bool) -> HeaderSearch:
    root = None
    if HEADER_FLAG in profile:
        root = HEADER_ROOT
    elif DRIVER_FLAG in profile:
        root = DRIVER_ROOT
    explicit = root is not None and (
        EXPLICIT_EQUALS in profile or EXPLICIT_VARIABLE in profile
    )
    if explicit and explicit_present:
        return HeaderSearch(f"{root}/{EXPLICIT_DIR}")
    if root and NO_STANDARD not in profile:
        return HeaderSearch(f"{root}/usr/include")
    diagnostic = (
        "no-search-path"
        if NO_STANDARD in profile and not explicit
        else "missing-header"
    )
    return HeaderSearch(None, diagnostic)


def minimum_cover() -> dict[Profile, Profile]:
    """Preserve both header contexts and the independently selected linker root."""
    selected: dict[tuple[HeaderSearch, HeaderSearch, str], Profile] = {}
    return {
        p: selected.setdefault(
            (
                header_search(p, explicit_present=True),
                header_search(p, explicit_present=False),
                linker_root(p),
            ),
            p,
        )
        for p in PROFILES
    }
