"""Bound GCC x86-64 floating evaluation, rounding and x87 return settings."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

MATH = "-mfpmath="
PRECISION = "-fexcess-precision="
STORE = "-ffloat-store"
NO_STORE = "-fno-float-store"
X87 = "-m80387"
NO_X87 = "-mno-80387"
HARD = "-mhard-float"
SOFT = "-msoft-float"
RETURN_X87 = "-mfp-ret-in-387"
NO_RETURN_X87 = "-mno-fp-ret-in-387"
MATH_VALUES = ("387", "sse", "both", "387+sse", "387,sse", "sse+387", "sse,387")
PRECISION_VALUES = ("fast", "standard", "16")
_FALLBACK_WARNING = "cc1: warning: 387 instruction set disabled, using SSE arithmetics"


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

    def _toggle(
        self, positives: tuple[str, ...], negatives: tuple[str, ...], *, default: bool
    ) -> bool:
        return next(
            (
                flag in positives
                for flag in reversed(self.flags)
                if flag in (*positives, *negatives)
            ),
            default,
        )

    @property
    def hardware(self) -> bool:
        return self._toggle((X87, HARD), (NO_X87, SOFT), default=True)

    @property
    def x87_return(self) -> bool:
        return self._toggle((RETURN_X87,), (NO_RETURN_X87,), default=True)

    @property
    def store(self) -> bool:
        return self._toggle((STORE,), (NO_STORE,), default=False)

    @property
    def math(self) -> str:
        selected = self.value(MATH) or "sse"
        if selected in ("sse", "387"):
            return selected
        return "387+sse"

    @property
    def effective_math(self) -> str:
        return "sse" if self.fallback_warning else self.math

    @property
    def fallback_warning(self) -> str:
        return _FALLBACK_WARNING if not self.hardware and self.math == "387+sse" else ""

    @property
    def precision(self) -> str:
        return self.value(PRECISION) or "standard"

    @property
    def precision_refused(self) -> bool:
        return self.hardware and self.math == "387" and self.precision == "16"

    @property
    def extended_refused(self) -> bool:
        return self.precision_refused or not (self.hardware and self.x87_return)

    @property
    def software_helpers(self) -> bool:
        return not self.hardware and self.math == "387"

    @property
    def evaluation_method(self) -> str:
        return (
            "2"
            if self.hardware and self.math == "387"
            else "-1"
            if self.effective_math == "387+sse"
            else "0"
        )

    @property
    def compiler_settings(self) -> dict[str, str]:
        return {
            MATH: self.effective_math,
            PRECISION + "[fast|standard|16]": self.value(PRECISION) or "[default]",
            STORE: "[enabled]" if self.store else "[disabled]",
            X87: "[enabled]" if self.hardware else "[disabled]",
            HARD: "[enabled]" if self.hardware else "[disabled]",
            SOFT: "[disabled]" if self.hardware else "[enabled]",
            RETURN_X87: "[enabled]" if self.x87_return else "[disabled]",
        }

    @property
    def client_results(self) -> tuple[int, int]:
        if self.math == "387" and self.hardware:
            if self.precision != "fast":
                return (1, 0)
            if not self.store:
                return (1, 1)
        return (0, 0)

    @property
    def artifact_key(self) -> tuple[object, ...]:
        if self.precision_refused:
            return ("precision_refused", self.x87_return)
        if self.software_helpers:
            return ("software", self.store)
        if self.math == "387":
            return ("x87", self.precision, self.store, self.extended_refused)
        mixed_fast = (
            self.effective_math == "387+sse"
            and self.precision == "fast"
            and not self.store
        )
        return (
            "sse",
            mixed_fast,
            self.store,
            self.extended_refused,
            self.fallback_warning,
        )


_MATH = ((), *((MATH + value,) for value in MATH_VALUES))
_CANONICAL = ((), (MATH + "387",), (MATH + "sse",), (MATH + "both",))
_PRECISION = ((), *((PRECISION + value,) for value in PRECISION_VALUES))
_STORE = ((), (STORE,), (NO_STORE,))
_HARD = ((), (X87,), (NO_X87,), (HARD,), (SOFT,))
_RETURN = ((), (RETURN_X87,), (NO_RETURN_X87,))
_BASE = product(_MATH, _PRECISION, _STORE, _HARD, ((),))
_RETURN_CONTEXTS = product(_CANONICAL, _PRECISION, _STORE[:2], _HARD, _RETURN[1:])
_MATH_ORDERS = product(
    permutations(tuple(MATH + value for value in MATH_VALUES), 2),
    ((),),
    ((),),
    ((), (SOFT,)),
    ((),),
)
_PRECISION_ORDERS = product(
    _CANONICAL,
    permutations(tuple(PRECISION + value for value in PRECISION_VALUES), 2),
    _STORE[:2],
    ((), (SOFT,)),
    ((),),
)
_HARD_ORDERS = product(
    _CANONICAL, _PRECISION[:2], ((),), permutations((X87, NO_X87, HARD, SOFT), 2), ((),)
)
_STORE_ORDERS = product(
    _CANONICAL, _PRECISION[:2], permutations((STORE, NO_STORE)), ((), (SOFT,)), ((),)
)
_RETURN_ORDERS = product(
    _CANONICAL,
    _PRECISION[:2],
    ((),),
    ((), (SOFT,)),
    permutations((RETURN_X87, NO_RETURN_X87)),
)
PROFILES = tuple(
    dict.fromkeys(
        Profile((*math, *precision, *store, *hard, *ret))
        for math, precision, store, hard, ret in (
            *_BASE,
            *_RETURN_CONTEXTS,
            *_MATH_ORDERS,
            *_PRECISION_ORDERS,
            *_HARD_ORDERS,
            *_STORE_ORDERS,
            *_RETURN_ORDERS,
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
