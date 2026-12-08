"""Bound GCC lifetime lowering and a destructor visibility control."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

THREADSAFE = "-fthreadsafe-statics"
NO_THREADSAFE = "-fno-threadsafe-statics"
CXA_ATEXIT = "-fuse-cxa-atexit"
NO_CXA_ATEXIT = "-fno-use-cxa-atexit"
EXCEPTION_PTR = "-fuse-cxa-get-exception-ptr"
NO_EXCEPTION_PTR = "-fno-use-cxa-get-exception-ptr"
DESTRUCTOR_EXPORTS = ("_ZN7GuardedD1Ev", "_ZN7GuardedD2Ev")
GUARD_IMPORTS = ("__cxa_guard_abort", "__cxa_guard_acquire", "__cxa_guard_release")
EXCEPTION_IMPORT = "__cxa_get_exception_ptr"


def _orders(enabled: str, disabled: str) -> tuple[tuple[str, ...], ...]:
    return (), (enabled,), (disabled,), (enabled, disabled), (disabled, enabled)


@dataclass(frozen=True)
class Profile:
    public_type: bool
    guards: tuple[str, ...]
    atexit: tuple[str, ...]
    exception_ptr: tuple[str, ...]

    @property
    def name(self) -> str:
        visibility = "public" if self.public_type else "hidden"
        return "--".join(
            (
                visibility,
                *(
                    "+".join(order) or "default"
                    for order in (self.guards, self.atexit, self.exception_ptr)
                ),
            )
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return ("-std=c++17", *self.guards, *self.atexit, *self.exception_ptr)

    @property
    def uses_guards(self) -> bool:
        return self.guards[-1:] != (NO_THREADSAFE,)

    @property
    def uses_cxa_atexit(self) -> bool:
        return self.atexit[-1:] != (NO_CXA_ATEXIT,)

    @property
    def uses_exception_ptr(self) -> bool:
        return self.exception_ptr[-1:] != (NO_EXCEPTION_PTR,)

    @property
    def exposes_destructors(self) -> bool:
        return self.public_type and self.uses_cxa_atexit

    @property
    def lifecycle_exit(self) -> int:
        return 48 if self.uses_exception_ptr else 47


PROFILES = tuple(
    Profile(*fields)
    for fields in product(
        (True, False),
        _orders(THREADSAFE, NO_THREADSAFE),
        _orders(CXA_ATEXIT, NO_CXA_ATEXIT),
        _orders(EXCEPTION_PTR, NO_EXCEPTION_PTR),
    )
)


def minimum_cover() -> dict[Profile, Profile]:
    selected: dict[tuple[bool, bool, bool, bool], Profile] = {}
    return {
        profile: selected.setdefault(
            (
                profile.uses_guards,
                profile.uses_cxa_atexit,
                profile.uses_exception_ptr,
                profile.exposes_destructors,
            ),
            profile,
        )
        for profile in PROFILES
    }
