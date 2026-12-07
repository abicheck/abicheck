"""Declare the finite GCC switch, fallthrough and promotion domain."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

FALLTHROUGH = "-Wimplicit-fallthrough"
FALLTHROUGH_LEVELS = tuple(range(6))
SWITCH_WARNINGS = (
    "switch",
    "switch-enum",
    "switch-default",
    "switch-bool",
    "switch-outside-range",
    "switch-unreachable",
    "jump-misses-init",
    "duplicated-branches",
    "duplicated-cond",
)
BUNDLES = ("-Wall", "-Wextra")
SEVERITIES = ("-Werror", "-Wno-error")


def _toggles(warning: str) -> tuple[str, ...]:
    return tuple(
        "-W" + prefix + warning for prefix in ("", "no-", "error=", "no-error=")
    )


def _local_orders(flags: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in flags), *permutations(flags, 2))


def _pair_orders(
    left: tuple[str, ...], right: tuple[str, ...]
) -> tuple[tuple[str, ...], ...]:
    return tuple(order for a, b in product(left, right) for order in ((a, b), (b, a)))


def _switch_orders() -> tuple[tuple[str, ...], ...]:
    adjacent = _pair_orders(_toggles("switch"), _toggles("switch-enum"))
    local = tuple(
        order
        for warning in SWITCH_WARNINGS
        for order in (
            *_local_orders((*_toggles(warning), *SEVERITIES)),
            *_pair_orders(_toggles(warning), BUNDLES),
        )
    )
    return (*_local_orders((*BUNDLES, *SEVERITIES)), *local, *adjacent)


_FALLTHROUGH_FLAGS = (
    FALLTHROUGH,
    f"-Wno-{FALLTHROUGH[2:]}",
    *(f"{FALLTHROUGH}={level}" for level in FALLTHROUGH_LEVELS),
    f"-Werror={FALLTHROUGH[2:]}",
    f"-Wno-error={FALLTHROUGH[2:]}",
)
_FALLTHROUGH_ORDERS = (
    *_local_orders((*_FALLTHROUGH_FLAGS, *SEVERITIES)),
    *_pair_orders(_FALLTHROUGH_FLAGS, BUNDLES),
    *((f"-Werror={FALLTHROUGH[2:]}={level}",) for level in FALLTHROUGH_LEVELS),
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
                    ("c", "c++"), (*_switch_orders(), *_FALLTHROUGH_ORDERS)
                )
            ),
            *(
                Profile(language, "-O0", options)
                for language, options in product(
                    ("c", "c++"),
                    ((), *((flag,) for flag in BUNDLES), *_FALLTHROUGH_ORDERS),
                )
            ),
        )
    )
)
