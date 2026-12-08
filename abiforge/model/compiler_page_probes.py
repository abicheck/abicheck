"""Bound GCC x86-64 stack checks and stack-clash page probe settings."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

CHECK = "-fstack-check"
CLASH = "-fstack-clash-protection"
NO_CLASH = "-fno-stack-clash-protection"
INTERVAL = "--param=stack-clash-protection-probe-interval="
GUARD = "--param=stack-clash-protection-guard-size="
FRAME_SIZES = (16384, 131072)
INTERVAL_VALUES = range(10, 17)
GUARD_VALUES = range(12, 31)
_CHECK_MODES = {
    CHECK: "specific",
    "-fno-stack-check": "no",
    f"{CHECK}=no": "no",
    f"{CHECK}=generic": "generic",
    f"{CHECK}=specific": "specific",
}


@dataclass(frozen=True)
class Profile:
    flags: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return "+".join(self.flags) or "default"

    @property
    def check_mode(self) -> str:
        return next(
            (
                _CHECK_MODES[flag]
                for flag in reversed(self.flags)
                if flag in _CHECK_MODES
            ),
            "no",
        )

    @property
    def clash_enabled(self) -> bool:
        return next(
            (
                flag == CLASH
                for flag in reversed(self.flags)
                if flag in (CLASH, NO_CLASH)
            ),
            False,
        )

    def _parameter(self, prefix: str) -> int:
        return next(
            (
                int(flag[len(prefix) :])
                for flag in reversed(self.flags)
                if flag.startswith(prefix)
            ),
            12,
        )

    @property
    def interval(self) -> int:
        return self._parameter(INTERVAL)

    @property
    def guard(self) -> int:
        return self._parameter(GUARD)

    @property
    def warns_about_check(self) -> bool:
        return self.clash_enabled and self.check_mode != "no"

    def clash_probe_step(self, frame_size: int) -> int:
        if not self.clash_handles_frame(frame_size) or frame_size < 1 << self.interval:
            return 0
        return 1 << self.interval

    def clash_handles_frame(self, frame_size: int) -> bool:
        return self.clash_enabled and frame_size >= 1 << self.guard

    @property
    def artifact_key(self) -> tuple[object, ...]:
        return (
            "no" if self.clash_enabled else self.check_mode,
            *(
                (self.clash_handles_frame(size), self.clash_probe_step(size))
                for size in FRAME_SIZES
            ),
        )


_CANONICAL_CHECKS = ((), (f"{CHECK}=generic",), (f"{CHECK}=specific",))
_CLASH_CHOICES = ((), (CLASH,), (NO_CLASH,))
_PARAMETER_GRID = product(
    _CANONICAL_CHECKS,
    ((), (CLASH,)),
    ((), *((f"{INTERVAL}{n}",) for n in INTERVAL_VALUES)),
    ((), *((f"{GUARD}{n}",) for n in GUARD_VALUES)),
)
# Exercise all spellings and both orders wherever separate families interact.
# Numeric overrides cross the fixture's guard thresholds and the probe interval
# endpoints in both orders. The Cartesian grid above contains every valid value.
_PROFILES = (
    *(
        Profile((*check, *clash, *interval, *guard))
        for check, clash, interval, guard in _PARAMETER_GRID
    ),
    *(
        Profile((*check, *clash))
        for check, clash in product(
            ((), *((flag,) for flag in _CHECK_MODES)), _CLASH_CHOICES
        )
    ),
    *(
        Profile((clash[0], check))
        for clash, check in product(_CLASH_CHOICES[1:], _CHECK_MODES)
    ),
    *(
        Profile((*check, *clash))
        for check, clash in product(permutations(_CHECK_MODES, 2), _CLASH_CHOICES)
    ),
    *(
        Profile((*check, *clash))
        for check, clash in product(
            ((), *((flag,) for flag in _CHECK_MODES)), permutations((CLASH, NO_CLASH))
        )
    ),
    *(
        Profile((*check, *clash, f"{prefix}{first}", f"{prefix}{last}"))
        for check, clash, (prefix, first, last) in product(
            _CANONICAL_CHECKS,
            _CLASH_CHOICES,
            (
                (INTERVAL, 10, 16),
                (INTERVAL, 16, 10),
                (GUARD, 14, 15),
                (GUARD, 15, 14),
                (GUARD, 17, 18),
                (GUARD, 18, 17),
            ),
        )
    ),
)
PROFILES = tuple(dict.fromkeys(_PROFILES))


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    groups: dict[tuple[object, ...], Profile] = {}
    result = {}
    for profile in PROFILES:
        key = profile.artifact_key
        if not artifacts_only:
            key += (
                profile.clash_enabled,
                profile.warns_about_check,
                profile.interval,
                profile.guard,
            )
        result[profile] = groups.setdefault(key, profile)
    return result
