"""Ordered GCC intermediate-file flags at each effective driver stage."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

from abiforge.model.compiler_driver_stages import OPTIONS as STOP_OPTIONS, output_stage

PIPE = "-pipe"
_SAVE = "-save-temps"
_SAVE_LOCATIONS = {
    "-save-temps=cwd": "cwd",
    "-save-temps=obj": "output",
}
_OPTIONS = (PIPE, _SAVE, *_SAVE_LOCATIONS)


@dataclass(frozen=True)
class Profile:
    stop: tuple[str, ...]
    options: tuple[str, ...]

    @property
    def flags(self) -> tuple[str, ...]:
        return (*self.stop, *self.options)

    @property
    def name(self) -> str:
        stage = self.stop[0].removeprefix("-") if self.stop else "link"
        return "+".join((stage, *(flag.removeprefix("-") for flag in self.options)))

    @property
    def stage(self) -> str:
        return output_stage(self.stop)

    @property
    def retention(self) -> str:
        return next(
            (
                _SAVE_LOCATIONS[flag]
                for flag in reversed(self.options)
                if flag in _SAVE_LOCATIONS
            ),
            "output" if _SAVE in self.options else "",
        )

    @property
    def pipe_warning(self) -> bool:
        return bool(self.retention) and PIPE in self.options

    @property
    def assembler_input(self) -> str:
        if self.stage not in ("ET_DYN", "ET_REL"):
            return "none"
        if self.retention:
            return "retained-file"
        return "pipe" if PIPE in self.options else "temporary-file"


PROFILES = tuple(
    Profile(stop, order)
    for stop in ((), *((flag,) for flag in STOP_OPTIONS))
    for size in range(len(_OPTIONS) + 1)
    for order in permutations(_OPTIONS, size)
)


def minimum_cover() -> dict[Profile, Profile]:
    """Predict equivalence from stage, retention, assembler input and diagnostics."""
    representatives: dict[tuple[str, str, str, bool], Profile] = {}
    cover = {}
    for profile in PROFILES:
        # Preprocess-only observes -fpch-preprocess but writes no retained sidecars.
        retention = (
            "enabled"
            if profile.stage == "preprocessed" and profile.retention
            else profile.retention
        )
        key = (profile.stage, retention, profile.assembler_input, profile.pipe_warning)
        cover[profile] = representatives.setdefault(key, profile)
    return cover
