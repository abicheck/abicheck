"""Bound the x86-64 GCC stack-canary guard address and selector order."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_stack_canaries import DISABLED, STRONG

GUARD = "-mstack-protector-guard="
REGISTER = "-mstack-protector-guard-reg="
OFFSET = "-mstack-protector-guard-offset="
SYMBOL = "-mstack-protector-guard-symbol="
GLOBAL_SYMBOL = "__stack_chk_guard"
GUARD_VALUES = ("tls", "global")
REGISTER_VALUES = ("fs", "%fs", "gs", "%gs")
OFFSET_VALUES = (
    "-2147483648",
    "-8",
    "-0x8",
    "0",
    "32",
    "040",
    "40",
    "+40",
    "0x28",
    "48",
    "2147483647",
)
SYMBOL_VALUES = ("fixture_canary", "alternate_canary")
CONFIGURED_GS_OFFSETS = (-8, 0, 32, 40, 48)


def offset_value(value: str) -> int | None:
    """Interpret GCC's signed 32-bit integer with C base autodetection."""
    if not re.fullmatch(r"[+-]?(?:0[xX][0-9a-fA-F]+|0[0-7]*|[1-9][0-9]*)", value):
        return None
    digits = value.lstrip("+-")
    base = (
        16 if digits.lower().startswith("0x") else 8 if digits.startswith("0") else 10
    )
    try:
        parsed = int(value, base)
    except ValueError:
        return None
    return parsed if -(1 << 31) <= parsed < 1 << 31 else None


@dataclass(frozen=True)
class Profile:
    flags: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return "+".join(self.flags) or "default"

    def value(self, prefix: str) -> str:
        return next(
            (
                flag[len(prefix) :]
                for flag in reversed(self.flags)
                if flag.startswith(prefix)
            ),
            "",
        )

    @property
    def protected(self) -> bool:
        return next(
            (
                flag == STRONG
                for flag in reversed(self.flags)
                if flag in (STRONG, DISABLED)
            ),
            False,
        )

    @property
    def guard(self) -> str:
        return self.value(GUARD) or "tls"

    @property
    def register(self) -> str:
        return self.value(REGISTER).lstrip("%") or "fs"

    @property
    def offset(self) -> int:
        spelling = self.value(OFFSET)
        result = offset_value(spelling) if spelling else 40
        if result is None:
            raise ValueError(f"invalid guard offset in {self.name}")
        return result

    @property
    def dependency(self) -> str:
        if not self.protected:
            return ""
        return GLOBAL_SYMBOL if self.guard == "global" else self.value(SYMBOL)

    @property
    def runtime_available(self) -> bool:
        if not self.protected or self.guard == "global":
            return True
        if self.dependency:
            return False
        return (
            self.offset == 40
            if self.register == "fs"
            else self.offset in CONFIGURED_GS_OFFSETS
        )

    @property
    def compiler_settings(self) -> dict[str, str]:
        return {
            GUARD: self.guard,
            REGISTER: self.value(REGISTER),
            OFFSET: self.value(OFFSET),
            SYMBOL: self.value(SYMBOL),
            STRONG: "[enabled]" if self.protected else "[disabled]",
        }

    @property
    def artifact_key(self) -> tuple[object, ...]:
        if not self.protected:
            return ("uninstrumented",)
        if self.guard == "global":
            return ("global",)
        if self.dependency:
            return ("named", self.register, self.dependency)
        return ("fixed", self.register, self.offset)


_AXES = tuple(
    ((), *((f"{prefix}{value}",) for value in values))
    for prefix, values in (
        (GUARD, GUARD_VALUES),
        (REGISTER, REGISTER_VALUES),
        (OFFSET, OFFSET_VALUES),
        (SYMBOL, SYMBOL_VALUES),
    )
)
_GRID = (
    Profile((*protection, *guard, *register, *offset, *symbol))
    for protection, guard, register, offset, symbol in product(((), (STRONG,)), *_AXES)
)
# Replay the last-selector rule under TLS and under the global override. The
# numeric pairs cross the configured slot, encoding aliases and range edges.
_MODE_ORDERS = (
    Profile((STRONG, *guesses, *order))
    for guesses, order in product(
        ((), (f"{REGISTER}gs", f"{OFFSET}48", f"{SYMBOL}{SYMBOL_VALUES[0]}")),
        permutations(tuple(GUARD + item for item in GUARD_VALUES)),
    )
)
_ADDRESS_ORDERS = (
    Profile((STRONG, *guard, first, last))
    for guard, (first, last) in product(
        _AXES[0],
        (
            *permutations(tuple(REGISTER + item for item in REGISTER_VALUES), 2),
            *permutations(tuple(SYMBOL + item for item in SYMBOL_VALUES)),
            *(
                tuple(OFFSET + item for item in order)
                for pair in (
                    ("-2147483648", "2147483647"),
                    ("-8", "48"),
                    ("040", "0x28"),
                )
                for order in permutations(pair)
            ),
        ),
    )
)
_PROTECTION_ORDERS = (
    Profile((*order, *options))
    for order, options in product(
        ((DISABLED,), (STRONG, DISABLED), (DISABLED, STRONG)),
        (
            (),
            (f"{GUARD}global",),
            (f"{REGISTER}gs", f"{OFFSET}48"),
            (f"{REGISTER}gs", f"{SYMBOL}{SYMBOL_VALUES[0]}"),
        ),
    )
)
_SYMBOL_OFFSET_ORDERS = (
    Profile((STRONG, *guard, *register, symbol[0], offset[0]))
    for guard, register, symbol, offset in product(
        _AXES[0], _AXES[1], _AXES[3][1:], _AXES[2][1:]
    )
)
PROFILES = tuple(
    dict.fromkeys(
        (
            *_GRID,
            *_MODE_ORDERS,
            *_ADDRESS_ORDERS,
            *_PROTECTION_ORDERS,
            *_SYMBOL_OFFSET_ORDERS,
        )
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    groups: dict[tuple[object, ...], Profile] = {}
    result = {}
    for profile in PROFILES:
        key = profile.artifact_key
        if not artifacts_only:
            key += tuple(profile.compiler_settings.items())
        result[profile] = groups.setdefault(key, profile)
    return result
