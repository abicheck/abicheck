"""GCC x86-64 long-double format and storage option precedence."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations

_STORAGE_128 = "-m128bit-long-double"
REJECTED_STORAGE = "-m96bit-long-double"
_PRECISION = {
    "-mlong-double-64": 64,
    "-mlong-double-80": 80,
    "-mlong-double-128": 128,
}
_OPTIONS = (_STORAGE_128, REJECTED_STORAGE, *_PRECISION)
Profile = tuple[str, ...]
PROFILES = tuple(
    order for size in range(len(_OPTIONS) + 1) for order in permutations(_OPTIONS, size)
)


@dataclass(frozen=True)
class Format:
    size: int
    mantissa: int
    max_exponent: int
    echo_moves: tuple[str, ...]

    def layout(self) -> tuple[int, ...]:
        """Size, alignment, FP parameters and size/member offsets of Payload."""
        return (
            self.size,
            self.size,
            self.mantissa,
            self.max_exponent,
            3 * self.size,
            self.size,
            2 * self.size,
        )


FORMATS = {
    64: Format(8, 53, 1024, ("movsd %xmm0,-0x8(%rbp)", "movsd -0x8(%rbp),%xmm0")),
    80: Format(16, 64, 16384, ("fldt 0x10(%rbp)",)),
    128: Format(
        16, 113, 16384, ("movaps %xmm0,-0x10(%rbp)", "movdqa -0x10(%rbp),%xmm0")
    ),
}


def profile_name(profile: Profile) -> str:
    return "+".join(flag.removeprefix("-") for flag in profile) or "default"


def selected_format(profile: Profile) -> int | None:
    storage = next(
        (
            flag
            for flag in reversed(profile)
            if flag in (_STORAGE_128, REJECTED_STORAGE)
        ),
        None,
    )
    if storage == REJECTED_STORAGE:
        return None
    return next(
        (_PRECISION[flag] for flag in reversed(profile) if flag in _PRECISION), 80
    )


def minimum_cover() -> dict[Profile, Profile]:
    """Preserve each usable long-double format and the x86-64 driver rejection."""
    selected: dict[int | None, Profile] = {}
    return {
        profile: selected.setdefault(selected_format(profile), profile)
        for profile in PROFILES
    }
