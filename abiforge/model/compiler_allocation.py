"""Bound GCC aligned allocation and sized deallocation across dialects."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

ALIGNMENT = 64
DIALECTS = {"c++11": "201103L", "c++14": "201402L", "c++17": "201703L"}
ALIGNED = "-faligned-new"
NO_ALIGNED = "-fno-aligned-new"
SIZED = "-fsized-deallocation"
NO_SIZED = "-fno-sized-deallocation"
ALIGNMENT_VALUES = (16, 32, 64, 128)
_OPERATOR_VERSIONS = {
    "_Znwm": "GLIBCXX_3.4",
    "_ZdlPv": "GLIBCXX_3.4",
    "_ZdlPvm": "CXXABI_1.3.9",
    "_ZnwmSt11align_val_t": "CXXABI_1.3.11",
    "_ZdlPvSt11align_val_t": "CXXABI_1.3.11",
    "_ZdlPvmSt11align_val_t": "CXXABI_1.3.11",
}


def _orders(*flags: str) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in flags), *permutations(flags, 2))


ALIGNED_ORDERS = _orders(
    ALIGNED, NO_ALIGNED, *(f"{ALIGNED}={value}" for value in ALIGNMENT_VALUES)
)
SIZED_ORDERS = _orders(SIZED, NO_SIZED)


@dataclass(frozen=True)
class Profile:
    dialect: str
    aligned_flags: tuple[str, ...]
    sized_flags: tuple[str, ...]

    @property
    def name(self) -> str:
        return "--".join(
            (
                self.dialect,
                *(
                    "+".join(order) or "default"
                    for order in (self.aligned_flags, self.sized_flags)
                ),
            )
        )

    @property
    def flags(self) -> tuple[str, ...]:
        return (f"-std={self.dialect}", *self.aligned_flags, *self.sized_flags)

    @property
    def default_new_alignment(self) -> int | None:
        if not self.aligned_flags:
            return 16 if self.dialect == "c++17" else None
        final = self.aligned_flags[-1]
        if final == NO_ALIGNED:
            return None
        return int(final.partition("=")[2] or "16")

    @property
    def uses_aligned_overload(self) -> bool:
        alignment = self.default_new_alignment
        return alignment is not None and alignment < ALIGNMENT

    @property
    def uses_sized_overload(self) -> bool:
        if self.sized_flags:
            return self.sized_flags[-1] == SIZED
        return self.dialect != "c++11"

    @property
    def macros(self) -> dict[str, str]:
        values = {"__cplusplus": DIALECTS[self.dialect]}
        alignment = self.default_new_alignment
        if alignment is not None:
            values.update(
                __cpp_aligned_new="201606L",
                __STDCPP_DEFAULT_NEW_ALIGNMENT__=str(alignment),
            )
        if self.uses_sized_overload:
            values["__cpp_sized_deallocation"] = "201309L"
        return values

    @property
    def imports(self) -> dict[str, str]:
        aligned = "St11align_val_t" if self.uses_aligned_overload else ""
        sized = "m" if self.uses_sized_overload else ""
        return {
            symbol: _OPERATOR_VERSIONS[symbol]
            for symbol in (f"_Znwm{aligned}", f"_ZdlPv{sized}{aligned}")
        }

    @property
    def client_exit(self) -> int:
        return (23 if self.uses_aligned_overload else 11) + int(
            self.uses_sized_overload
        )


PROFILES = tuple(
    Profile(*args) for args in product(DIALECTS, ALIGNED_ORDERS, SIZED_ORDERS)
)


def minimum_cover(*, abi_only: bool = False) -> dict[Profile, Profile]:
    selected: dict[tuple[str, int | bool | None, bool], Profile] = {}
    return {
        profile: selected.setdefault(
            (
                "" if abi_only else profile.dialect,
                profile.uses_aligned_overload
                if abi_only
                else profile.default_new_alignment,
                profile.uses_sized_overload,
            ),
            profile,
        )
        for profile in PROFILES
    }
