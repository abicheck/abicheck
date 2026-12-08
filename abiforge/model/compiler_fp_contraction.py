"""Bound GCC's scalar multiply-add contraction in strict and GNU C11."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

CONTRACT = "-ffp-contract="
CONTRACT_VALUES = ("off", "on", "fast")
AVX = "-mavx"
NO_AVX = "-mno-avx"
FMA = "-mfma"
NO_FMA = "-mno-fma"
ISA_FLAGS = (AVX, NO_AVX, FMA, NO_FMA)
DIALECTS = ("-std=c11", "-std=gnu11")
LEVELS = ("-O0", "-Og", "-O1", "-O2", "-O3", "-Os", "-Oz", "-Ofast")
FUSED_RESULT = "-0x1p-54"
UNFUSED_RESULT = "0x0p+0"
FUNCTIONS = ("in_expression", "in_two_statements", "after_volatile", "explicit_fma")
QUERY_MACROS = (
    "__AVX__",
    "__FMA__",
    "__FAST_MATH__",
    "__FINITE_MATH_ONLY__",
    "__OPTIMIZE__",
    "__OPTIMIZE_SIZE__",
    "__STRICT_ANSI__",
)
_OPTIMIZING_CONTRACTION = frozenset(("-O2", "-O3", "-Os", "-Oz", "-Ofast"))
_OPTIMIZING_SIZE = frozenset(("-Os", "-Oz"))


@dataclass(frozen=True)
class Profile:
    dialect: str = DIALECTS[0]
    optimization: str = "-O2"
    isa: tuple[str, ...] = ()
    contraction: tuple[str, ...] = ()

    @property
    def flags(self) -> tuple[str, ...]:
        return self.dialect, self.optimization, *self.isa, *self.contraction

    @property
    def name(self) -> str:
        return "+".join(self.flags)

    @property
    def vector_features(self) -> tuple[bool, bool]:
        last_avx = max(
            (i for i, flag in enumerate(self.isa) if flag in (AVX, NO_AVX)), default=-1
        )
        last_fma = max(
            (i for i, flag in enumerate(self.isa) if flag in (FMA, NO_FMA)), default=-1
        )
        fma = (
            last_fma != -1
            and self.isa[last_fma] == FMA
            and (last_avx < last_fma or self.isa[last_avx] == AVX)
        )
        avx = fma or (last_avx != -1 and self.isa[last_avx] == AVX)
        return avx, fma

    @property
    def reported_contraction(self) -> str:
        return (
            self.contraction[-1].removeprefix(CONTRACT) if self.contraction else "fast"
        )

    @property
    def compiler_macros(self) -> dict[str, str]:
        avx, fma = self.vector_features
        fast = self.optimization == "-Ofast"
        macros = {
            "__AVX__": avx,
            "__FMA__": fma,
            "__FAST_MATH__": fast,
            "__OPTIMIZE__": self.optimization != "-O0",
            "__OPTIMIZE_SIZE__": self.optimization in _OPTIMIZING_SIZE,
            "__STRICT_ANSI__": self.dialect == "-std=c11",
        }
        return {
            **{name: "1" for name, present in macros.items() if present},
            "__FINITE_MATH_ONLY__": str(int(fast)),
        }

    @property
    def fused_instructions(self) -> tuple[bool, bool, bool, bool]:
        _, fma = self.vector_features
        if not fma:
            return False, False, False, False
        requested = self.reported_contraction
        fast_policy = (
            bool(self.contraction)
            or self.dialect == "-std=gnu11"
            or self.optimization == "-Ofast"
        )
        cross_statement = (
            fast_policy
            and requested == "fast"
            and self.optimization in _OPTIMIZING_CONTRACTION
        )
        return requested == "on" or cross_statement, cross_statement, False, True

    @property
    def client_values(self) -> tuple[str, ...]:
        # The explicit operation is fused even when implemented by libm.
        return tuple(
            FUSED_RESULT if fused else UNFUSED_RESULT
            for fused in (*self.fused_instructions[:3], True)
        )

    @property
    def artifact_key(self) -> tuple[object, ...]:
        level = {
            "-O3": "-O2",
            "-Ofast": "-O2",
            "-Oz": "-Os",
        }.get(self.optimization, self.optimization)
        fused = self.fused_instructions
        # For this fixture, expression-only fusion gives the -O1 artifacts at both size levels.
        if level == "-Os" and fused == (True, False, False, True):
            level = "-O1"
        return level, self.vector_features, fused

    @property
    def joint_key(self) -> tuple[object, ...]:
        return (
            *self.artifact_key,
            self.reported_contraction,
            tuple(sorted(self.compiler_macros.items())),
        )


_CONTRACT_FLAGS = tuple(CONTRACT + value for value in CONTRACT_VALUES)
_SINGLE_CONTRACTION = ((), *((flag,) for flag in _CONTRACT_FLAGS))
_SINGLE_ISA = ((), *((flag,) for flag in ISA_FLAGS))
PROFILES = (
    *(
        Profile(*selection)
        for selection in product(DIALECTS, LEVELS, _SINGLE_ISA, _SINGLE_CONTRACTION)
    ),
    *(
        Profile(*selection)
        for selection in product(
            DIALECTS,
            ("-O0", "-O2", "-Ofast"),
            tuple(permutations(ISA_FLAGS, 2)),
            _SINGLE_CONTRACTION,
        )
    ),
    *(
        Profile(*selection)
        for selection in product(
            DIALECTS,
            LEVELS,
            ((), (AVX,), (FMA,)),
            tuple(permutations(_CONTRACT_FLAGS, 2)),
        )
    ),
)


def minimum_cover(
    *, artifacts_only: bool = False, runtime_only: bool = False
) -> dict[Profile, Profile]:
    groups: dict[tuple[object, ...], Profile] = {}
    result = {}
    for profile in PROFILES:
        if runtime_only:
            key: tuple[object, ...] = profile.client_values
        else:
            key = profile.artifact_key if artifacts_only else profile.joint_key
        result[profile] = groups.setdefault(key, profile)
    return result
