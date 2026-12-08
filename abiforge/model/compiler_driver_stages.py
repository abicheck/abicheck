"""GCC stage selection with a shared-link request and ordered stop options."""

from __future__ import annotations

from itertools import permutations

_STAGES = (
    ("-E", "preprocessed"),
    ("-fsyntax-only", "none"),
    ("-S", "assembly"),
    ("-c", "ET_REL"),
)
OPTIONS = tuple(option for option, _ in _STAGES)
PROFILES = tuple(
    order for size in range(len(OPTIONS) + 1) for order in permutations(OPTIONS, size)
)


def output_stage(profile: tuple[str, ...]) -> str:
    return next((stage for option, stage in _STAGES if option in profile), "ET_DYN")


def minimum_cover() -> dict[tuple[str, ...], tuple[str, ...]]:
    """Keep the shortest ordered invocation for each required output stage."""
    by_stage: dict[str, tuple[str, ...]] = {}
    for profile in PROFILES:
        by_stage.setdefault(output_stage(profile), profile)
    return {profile: by_stage[output_stage(profile)] for profile in PROFILES}
