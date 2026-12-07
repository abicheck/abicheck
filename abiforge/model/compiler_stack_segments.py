"""Bound GCC split stack and stack-limit interactions on Linux x86-64."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_page_probes import CHECK

SPLIT = "-fsplit-stack"
NO_SPLIT = "-fno-split-stack"
LIMIT = "-fstack-limit"
NO_LIMIT = "-fno-stack-limit"
REGISTER = "-fstack-limit-register="
FLOOR = "-fstack-limit-symbol="
REGISTERS = ("r14", "%r14", "r15", "%r15")
FLOORS = ("fixture_stack_floor", "alternate_stack_floor")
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
    def split(self) -> bool:
        return next(
            (
                flag == SPLIT
                for flag in reversed(self.flags)
                if flag in (SPLIT, NO_SPLIT)
            ),
            False,
        )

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
    def rejected(self) -> bool:
        return LIMIT in self.flags

    @property
    def limit(self) -> str:
        for flag in reversed(self.flags):
            if flag.startswith(REGISTER):
                return flag[len(REGISTER) :].lstrip("%")
            if flag.startswith(FLOOR):
                return flag[len(FLOOR) :]
        return ""

    @property
    def link_dependency(self) -> str:
        return self.limit if self.limit in FLOORS else ""

    @property
    def compiler_settings(self) -> dict[str, str]:
        return {
            CHECK: f"{CHECK}=specific",
            f"{CHECK}=[no|generic|specific]": "",
            SPLIT: "[enabled]" if self.split else "[disabled]",
            LIMIT: "",
            f"{REGISTER}<register>": "",
            f"{FLOOR}<name>": "",
        }

    @property
    def artifact_key(self) -> tuple[object, ...]:
        return (1,) if self.rejected else (0, self.split, self.check_mode, self.limit)


_SPLITS = ((), (SPLIT,), (NO_SPLIT,))
_CHECKS = ((), *((flag,) for flag in _CHECK_MODES))
_TYPED_LIMITS = (
    *(REGISTER + reg for reg in REGISTERS),
    *(FLOOR + name for name in FLOORS),
)
_LIMITS = ((), (LIMIT,), (NO_LIMIT,), *((flag,) for flag in _TYPED_LIMITS))
_CANONICAL_CHECKS = ((), (f"{CHECK}=generic",), (f"{CHECK}=specific",))

_GRID = product(_SPLITS, _CHECKS, _LIMITS)
_SPLIT_ORDERS = product(permutations((SPLIT, NO_SPLIT)), _CHECKS, _LIMITS)
_CHECK_ORDERS = product(
    _SPLITS,
    permutations(_CHECK_MODES, 2),
    ((), (f"{REGISTER}r14",), (f"{FLOOR}{FLOORS[0]}",)),
)
_LIMIT_ORDERS = product(
    _SPLITS, _CANONICAL_CHECKS, permutations((*_TYPED_LIMITS, NO_LIMIT), 2)
)
_LIMIT_AFTER_SPLIT_CHECK = product(
    _TYPED_LIMITS,
    ((), (f"{CHECK}=generic",), (f"{CHECK}=specific",)),
    ((SPLIT,), (NO_SPLIT,)),
)
PROFILES = tuple(
    dict.fromkeys(
        (
            *(
                Profile((*split, *check, *limit))
                for split, check, limit in (
                    *_GRID,
                    *_SPLIT_ORDERS,
                    *_CHECK_ORDERS,
                    *_LIMIT_ORDERS,
                )
            ),
            *(
                Profile((limit, *check, *split))
                for limit, check, split in _LIMIT_AFTER_SPLIT_CHECK
            ),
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
