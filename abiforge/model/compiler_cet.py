"""Bound GCC x86-64 CET modes, landing pads and the LTO agreement check."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

CF = "-fcf-protection"
BRANCH = f"{CF}=branch"
RETURN = f"{CF}=return"
FULL = f"{CF}=full"
NONE = f"{CF}=none"
CHECK = f"{CF}=check"
MANUAL = "-mmanual-endbr"
NO_MANUAL = "-mno-manual-endbr"
SHADOW = "-mshstk"
NO_SHADOW = "-mno-shstk"
UNSUPPORTED_NEGATIVE = "-fno-cf-protection"
CF_VALUES = ("full", "branch", "return", "none", "check")
_CODES = {CF: 3, BRANCH: 1, RETURN: 2, FULL: 3, NONE: 0, CHECK: 8}


def cet_bits(flags: tuple[str, ...]) -> int:
    bits = 0
    for flag in flags:
        if flag == NONE:
            bits &= 8
        elif flag in _CODES:
            bits |= _CODES[flag]
    return bits


@dataclass(frozen=True)
class NativeProfile:
    flags: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return "+".join(self.flags) or "default"

    @property
    def bits(self) -> int:
        return cet_bits(self.flags)

    def _toggle(self, positive: str, negative: str) -> bool:
        return next(
            (
                flag == positive
                for flag in reversed(self.flags)
                if flag in (positive, negative)
            ),
            False,
        )

    @property
    def manual(self) -> bool:
        return self._toggle(MANUAL, NO_MANUAL)

    @property
    def shadow(self) -> bool:
        return self._toggle(SHADOW, NO_SHADOW)

    @property
    def artifact_key(self) -> tuple[object, ...]:
        return (self.bits & 3, bool(self.bits & 1) and self.manual, self.shadow)

    @property
    def joint_key(self) -> tuple[object, ...]:
        return (self.bits, self.manual, self.shadow)


_CF_CHOICES = ((), *((item,) for item in _CODES))
_MANUAL_CHOICES = ((), (MANUAL,), (NO_MANUAL,))
_SHADOW_CHOICES = ((), (SHADOW,), (NO_SHADOW,))
_NATIVE_CF = (
    *_CF_CHOICES,
    *permutations(_CODES, 2),
    (BRANCH, NONE, RETURN),
    (RETURN, NONE, BRANCH),
    (FULL, NONE, CHECK),
    (CHECK, NONE, FULL),
    (CHECK, BRANCH, RETURN),
    (BRANCH, CHECK, RETURN),
)
NATIVE_PROFILES = tuple(
    NativeProfile((*cf, *manual, *shadow))
    for cf, manual, shadow in (
        *product(_NATIVE_CF, _MANUAL_CHOICES, _SHADOW_CHOICES),
        *product(_CF_CHOICES, permutations((MANUAL, NO_MANUAL)), _SHADOW_CHOICES),
        *product(_CF_CHOICES, _MANUAL_CHOICES, permutations((SHADOW, NO_SHADOW))),
        *product(
            _CF_CHOICES,
            permutations((MANUAL, NO_MANUAL)),
            permutations((SHADOW, NO_SHADOW)),
        ),
    )
)


def native_cover(*, artifacts_only: bool = False) -> dict[NativeProfile, NativeProfile]:
    seen: dict[tuple[object, ...], NativeProfile] = {}
    result = {}
    for profile in NATIVE_PROFILES:
        key = profile.artifact_key if artifacts_only else profile.joint_key
        result[profile] = seen.setdefault(key, profile)
    return result


@dataclass(frozen=True)
class LtoProfile:
    first: tuple[str, ...] = ()
    second: tuple[str, ...] = ()
    checked: bool = False

    @property
    def name(self) -> str:
        return "/".join(
            (
                "+".join(self.first) or "default",
                "+".join(self.second) or "default",
                "check" if self.checked else "ordinary",
            )
        )

    @property
    def mismatch(self) -> tuple[str, str] | None:
        if not self.checked:
            return None
        # lto-wrapper uses the first stored selector from the first input
        # to check each stored selector in the subsequent input.
        first = (self.serialized(self.first) or (NONE,))[0]
        for flag in self.serialized(self.second) or (NONE,):
            if flag != first:
                return first.split("=", 1)[1], flag.split("=", 1)[1]
        return None

    @property
    def rejects(self) -> bool:
        return self.mismatch is not None

    @staticmethod
    def serialized(flags: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(FULL if flag == CF else flag for flag in flags)

    @property
    def joint_key(self) -> tuple[object, ...]:
        return (self.serialized(self.first), self.serialized(self.second), self.checked)

    @property
    def artifact_key(self) -> tuple[object, ...]:
        if self.mismatch is not None:
            return (1, *self.mismatch)
        first, second = cet_bits(self.first), cet_bits(self.second)
        return (0, bool(first & 1), first & second & 3)


_LTO_MODES = (*_CF_CHOICES, (BRANCH, RETURN), (RETURN, BRANCH))
LTO_PROFILES = tuple(
    LtoProfile(*values) for values in product(_LTO_MODES, _LTO_MODES, (False, True))
)


def lto_cover(*, artifacts_only: bool = False) -> dict[LtoProfile, LtoProfile]:
    seen: dict[tuple[object, ...], LtoProfile] = {}
    result = {}
    for profile in LTO_PROFILES:
        key = profile.artifact_key if artifacts_only else profile.joint_key
        result[profile] = seen.setdefault(key, profile)
    return result
