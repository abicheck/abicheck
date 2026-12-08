"""Declare finite GCC format-warning, promotion, and range-check domains."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

FORMAT = "-Wformat"
OVERFLOW = "-Wformat-overflow"
TRUNCATION = "-Wformat-truncation"
LEVELS = (0, 1, 2)
LEVEL_OPTIONS = (FORMAT, OVERFLOW, TRUNCATION)
MEMBERS = (
    "contains-nul",
    "diag",
    "extra-args",
    "nonliteral",
    "security",
    "signedness",
    "y2k",
    "zero-length",
)
GENERAL = ("-Werror", "-Wno-error")
ATTRIBUTE = ("-Wmissing-format-attribute", "-Wsuggest-attribute=format")


def _level_flags(option: str) -> tuple[str, ...]:
    return (option, "-Wno-" + option[2:], *(f"{option}={value}" for value in LEVELS))


def _member_flags(member: str) -> tuple[str, ...]:
    return tuple(
        "-W" + prefix + "format-" + member
        for prefix in ("", "no-", "error=", "no-error=")
    )


def _pairs(
    left: tuple[str, ...], right: tuple[str, ...]
) -> tuple[tuple[str, ...], ...]:
    return tuple(
        order for a, b in product(left, right) if a != b for order in ((a, b), (b, a))
    )


def _local_orders(flags: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in flags), *permutations(flags, 2))


_FORMAT_LEVELS = _level_flags(FORMAT)
_CANONICAL_FORMAT = ("-Wformat=0", "-Wformat=1", "-Wformat=2")
_PARENT_SEVERITY = ("-Werror=format", "-Wno-error=format")
_BUNDLES = ("-Wall", "-Wextra")
_MAIN_ORDERS = (
    *_local_orders((*_FORMAT_LEVELS, *_PARENT_SEVERITY, *GENERAL)),
    *((flag,) for flag in _BUNDLES),
    *_pairs(_BUNDLES, (*_CANONICAL_FORMAT, *GENERAL)),
    ("-Wall", "-Wextra"),
    ("-Wextra", "-Wall"),
)


def _member_orders(member: str) -> tuple[tuple[str, ...], ...]:
    choices = _member_flags(member)
    return (
        *((flag,) for flag in choices),
        *_pairs(choices, (*_CANONICAL_FORMAT, "-Werror=format")),
        *(("-Wformat=2", *local) for local in permutations(choices, 2)),
        *(("-Wformat=1", *local) for local in _pairs(choices[:1], GENERAL)),
    )


_MEMBER_ORDERS = tuple(order for member in MEMBERS for order in _member_orders(member))
_NESTED_ORDERS = tuple(
    ("-Wformat=2", *order)
    for order in _pairs(_member_flags("nonliteral"), _member_flags("security"))
)


def _range_orders(option: str) -> tuple[tuple[str, ...], ...]:
    choices = (
        *_level_flags(option),
        "-Werror=" + option[2:],
        "-Wno-error=" + option[2:],
    )
    return (
        *_local_orders(choices),
        *_pairs(choices, (*_CANONICAL_FORMAT, *GENERAL)),
    )


_RANGE_ORDERS = (*_range_orders(OVERFLOW), *_range_orders(TRUNCATION))
_ATTRIBUTE_ORDERS = (
    *_local_orders(
        (*ATTRIBUTE, "-Wno-missing-format-attribute", "-Wno-suggest-attribute=format")
    ),
    *_pairs(ATTRIBUTE, (*_CANONICAL_FORMAT, *GENERAL)),
    ("-Werror=missing-format-attribute",),
    ("-Werror=suggest-attribute=format",),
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
                        *_MAIN_ORDERS,
                        *_MEMBER_ORDERS,
                        *_NESTED_ORDERS,
                        *_RANGE_ORDERS,
                        *_ATTRIBUTE_ORDERS,
                    ),
                )
            ),
            *(
                Profile(language, "-O0", options)
                for language, options in product(
                    ("c", "c++"),
                    (
                        (),
                        *((flag,) for flag in _CANONICAL_FORMAT),
                        *_RANGE_ORDERS,
                    ),
                )
            ),
        )
    )
)
