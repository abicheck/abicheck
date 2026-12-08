"""Declare the bounded GCC trailing-array policy and warning domain."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

STRICT_FLEX = "-fstrict-flex-arrays"
LEVELS = (0, 1, 2, 3)
STRICT_WARNING = "-Wstrict-flex-arrays"
NESTED_WARNING = "-Wflex-array-member-not-at-end"

# Each pair describes the declared tail bound and a field-local override.
# None for the bound represents a flexible member with no declared bound.
TAILS: tuple[tuple[int | None, int | None], ...] = (
    (0, None),
    (1, None),
    (4, None),
    (None, None),
    *product((0, 1, 4), LEVELS),
)
_SIZE_UNKNOWN = (1 << 64) - 1
_MIN_FIXED_LEVEL = {0: 3, 1: 2, 4: 1}
_NEGATIVE = "-fno-strict-flex-arrays"
_POLICIES = (STRICT_FLEX, _NEGATIVE, *(f"{STRICT_FLEX}={level}" for level in LEVELS))
_CONTEXTS = (
    (),
    (STRICT_WARNING,),
    (NESTED_WARNING,),
    ("-Wall",),
    ("-Warray-bounds=1",),
    ("-Warray-bounds=2",),
    ("-Warray-bounds=0", STRICT_WARNING),
    ("-Warray-bounds=2", STRICT_WARNING),
)


def _warning_orders(warning: str) -> tuple[tuple[str, ...], ...]:
    toggles = tuple(
        "-W" + prefix + warning[2:] for prefix in ("", "no-", "error=", "no-error=")
    )
    generic = ("-Werror", "-Wno-error")
    return (
        *((flag,) for flag in toggles),
        *permutations(toggles, 2),
        *(
            ordering
            for own, general in product(toggles, generic)
            for ordering in ((own, general), (general, own))
        ),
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

    @property
    def level(self) -> int:
        policy = next(
            (flag for flag in reversed(self.options) if flag in _POLICIES), _NEGATIVE
        )
        if policy == STRICT_FLEX:
            return 3
        return int(policy.partition("=")[2] or 0)

    def client_values(self, layout: int) -> list[int]:
        values = [layout]
        use_type_bounds = self.language == "c" and self.optimization == "-O2"
        for count, local_level in TAILS:
            level = self.level if local_level is None else local_level
            bound = (
                count
                if count is not None
                and use_type_bounds
                and level >= _MIN_FIXED_LEVEL[count]
                else _SIZE_UNKNOWN
            )
            # An int prefix takes four bytes. Tail counts 1 and 4 both
            # produce an eight-byte structure at int alignment.
            values.extend((bound, 8 if count else 4, 4))
        return values


_ORDERS = ((), *((flag,) for flag in _POLICIES), *permutations(_POLICIES, 2))
_ANCHORS = ((), (f"{STRICT_FLEX}=1",), (f"{STRICT_FLEX}=3",))
_DIAGNOSTIC_ORDERS = (
    *(("-Warray-bounds=2", *order) for order in _warning_orders(STRICT_WARNING)),
    *_warning_orders(NESTED_WARNING),
)
PROFILES = tuple(
    dict.fromkeys(
        (
            *(
                Profile(language, "-O2", (*policy, *warning))
                for language, policy, warning in product(
                    ("c", "c++"), _ORDERS, _CONTEXTS
                )
            ),
            *(
                Profile(language, "-O0", (*policy, *warning))
                for language, policy, warning in product(
                    ("c", "c++"), _ORDERS[:7], _CONTEXTS
                )
            ),
            *(
                Profile(language, "-O2", (*policy, *warning))
                for language, policy, warning in product(
                    ("c", "c++"), _ANCHORS, _DIAGNOSTIC_ORDERS
                )
            ),
        )
    )
)
