"""Bounded GCC dependency modes with both spellings of an optional -MF path."""

from __future__ import annotations

from itertools import permutations
from typing import NamedTuple

_MODES = (
    ("-MM", "dependencies", False),
    ("-M", "dependencies", True),
    ("-MMD", "link", False),
    ("-MD", "link", True),
)
_OPTIONS = tuple(option for option, _, _ in _MODES)
_ORDERS = tuple(
    order for size in range(len(_OPTIONS) + 1) for order in permutations(_OPTIONS, size)
)
OVERRIDES = ("-MF", "-MFexplicit.d")
PROFILES = _ORDERS + tuple(
    order[:index] + (override,) + order[index:]
    for order in _ORDERS
    for index in range(len(order) + 1)
    for override in OVERRIDES
)


class Output(NamedTuple):
    phase: str
    system: bool
    depfile: str | None


def output(profile: tuple[str, ...]) -> Output:
    explicit = any(option in profile for option in OVERRIDES)
    for option, phase, system in _MODES:
        if option in profile:
            companion = "-MD" in profile or "-MMD" in profile
            depfile = (
                "explicit.d"
                if explicit
                else "provider.d"
                if companion
                else "provider.so"
            )
            return Output(phase, system, depfile)
    return Output("driver-error" if explicit else "link", False, None)


def minimum_cover() -> dict[tuple[str, ...], tuple[str, ...]]:
    by_output: dict[Output, tuple[str, ...]] = {}
    for profile in sorted(PROFILES, key=len):
        by_output.setdefault(output(profile), profile)
    return {profile: by_output[output(profile)] for profile in PROFILES}
