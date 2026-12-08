"""Declare finite GCC array, allocation-bound and warning-order domains."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import permutations, product

LEVEL_OPTIONS = ("-Warray-bounds", "-Warray-parameter")
LEVELS = (0, 1, 2)
SIZE_OPTIONS = ("-Walloca-larger-than", "-Wvla-larger-than")
SIZE_VALUES = (
    "0",
    "64",
    "119",
    "120",
    "121",
    "127",
    "128",
    "129",
    "1kB",
    "1KB",
    "1KiB",
)
BOOLEAN_WARNINGS = (
    "alloca",
    "array-compare",
    "array-temporaries",
    "sizeof-array-argument",
    "sizeof-array-div",
    "sizeof-pointer-div",
    "sizeof-pointer-memaccess",
    "vla",
    "vla-parameter",
    "zero-length-bounds",
)
BUNDLES = ("-Wall", "-Wextra")
SEVERITIES = ("-Werror", "-Wno-error")


def warning_size_matches(value: str) -> bool:
    return re.fullmatch(r"[0-9]+(?:[KMGTPEkmgtpe][iI]?B)?", value) is not None


def _toggles(flag: str) -> tuple[str, ...]:
    return tuple(
        "-W" + prefix + flag[2:] for prefix in ("", "no-", "error=", "no-error=")
    )


def _orders(flags: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in flags), *permutations(flags, 2))


def _pair_orders(
    left: tuple[str, ...], right: tuple[str, ...]
) -> tuple[tuple[str, ...], ...]:
    return tuple(order for a, b in product(left, right) for order in ((a, b), (b, a)))


def _level_orders(flag: str) -> tuple[tuple[str, ...], ...]:
    choices = (*_toggles(flag), *(f"{flag}={level}" for level in LEVELS))
    return (
        *_orders((*choices, *SEVERITIES)),
        *_pair_orders(choices, BUNDLES),
    )


def _size_orders(flag: str) -> tuple[tuple[str, ...], ...]:
    disabled = "-Wno-" + flag[2:]
    named_promote = "-Werror=" + flag[2:]
    named_demote = "-Wno-error=" + flag[2:]
    limits = tuple(f"{flag}={size}" for size in SIZE_VALUES)
    boundaries = (("119", "120"), ("127", "128"), ("1kB", "1KB"), ("1KB", "1KiB"))
    nested = (f"{named_promote}=119", f"{named_promote}=127", f"{named_promote}=1kB")
    negated = (disabled, f"{disabled}=127")
    return (
        *((choice,) for choice in (*limits, *negated, *nested)),
        *_pair_orders(limits, (*negated, *SEVERITIES, named_promote, named_demote)),
        *(
            order
            for lower, upper in boundaries
            for order in permutations((f"{flag}={lower}", f"{flag}={upper}"))
        ),
    )


_BOOLEAN_ORDERS = tuple(
    order
    for member in BOOLEAN_WARNINGS
    for order in (
        *_orders((*_toggles("-W" + member), *SEVERITIES)),
        *_pair_orders(_toggles("-W" + member), BUNDLES),
    )
)
_LEVEL_ORDERS = tuple(order for flag in LEVEL_OPTIONS for order in _level_orders(flag))
_SIZE_ORDERS = tuple(order for flag in SIZE_OPTIONS for order in _size_orders(flag))
_LOW_OPT_CONTROLS = (
    (),
    *((flag,) for flag in (*BUNDLES, "-Wvla", "-Walloca")),
    *((f"{flag}={level}",) for flag, level in product(LEVEL_OPTIONS, LEVELS)),
)


@dataclass(frozen=True)
class Profile:
    language: str
    optimization: str
    options: tuple[str, ...]

    @property
    def standard(self) -> str:
        return "-std=c11" if self.language == "c" else "-std=c++17"

    @property
    def flags(self) -> tuple[str, ...]:
        return self.standard, self.optimization, *self.options

    @property
    def name(self) -> str:
        return "+".join(self.flags)


PROFILES = tuple(
    dict.fromkeys(
        (
            *(
                Profile(language, "-O2", options)
                for language, options in product(
                    ("c", "c++"),
                    (
                        *_orders(BUNDLES),
                        *_BOOLEAN_ORDERS,
                        *_LEVEL_ORDERS,
                        *_SIZE_ORDERS,
                    ),
                )
            ),
            *(
                Profile(language, "-O0", options)
                for language, options in product(
                    ("c", "c++"), (*_LOW_OPT_CONTROLS, *_SIZE_ORDERS)
                )
            ),
        )
    )
)
