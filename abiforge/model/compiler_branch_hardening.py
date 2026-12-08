"""Bound GCC x86-64 indirect branch and return hardening profiles."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_cet import (
    BRANCH as CET_BRANCH,
    FULL as CET_FULL,
    RETURN as CET_RETURN,
    cet_bits,
)

INDIRECT = "-mindirect-branch="
RETURN = "-mfunction-return="
REGISTER = "-mindirect-branch-register"
NO_REGISTER = "-mno-indirect-branch-register"
CS = "-mindirect-branch-cs-prefix"
NO_CS = "-mno-indirect-branch-cs-prefix"
LARGE = "-mcmodel=large"
KINDS = ("keep", "thunk", "thunk-inline", "thunk-extern")
_OUT_OF_LINE = {"thunk", "thunk-extern"}
_LOCAL = {"thunk", "thunk-inline"}


@dataclass(frozen=True)
class Profile:
    flags: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return "+".join(self.flags) or "default"

    def _mode(self, prefix: str) -> str:
        return next(
            (
                flag[len(prefix) :]
                for flag in reversed(self.flags)
                if flag.startswith(prefix)
            ),
            "keep",
        )

    def _toggle(self, positive: str, negative: str) -> bool:
        return next(
            (
                flag == positive
                for flag in reversed(self.flags)
                if flag in (positive, negative)
            ),
            False,
        )

    @property
    def indirect(self) -> str:
        return self._mode(INDIRECT)

    @property
    def returned(self) -> str:
        return self._mode(RETURN)

    @property
    def cs(self) -> bool:
        return self._toggle(CS, NO_CS)

    @property
    def register(self) -> bool:
        return self._toggle(REGISTER, NO_REGISTER)

    @property
    def large(self) -> bool:
        return LARGE in self.flags

    @property
    def cet(self) -> int:
        return cet_bits(self.flags)

    @property
    def effective_cs(self) -> bool:
        return self.cs and self.indirect in _OUT_OF_LINE

    @property
    def effective_register(self) -> bool:
        return self.register and self.indirect == "keep"

    @property
    def conflicts(self) -> tuple[tuple[str, str], ...]:
        diagnostics = []
        for option, value in ((INDIRECT, self.indirect), (RETURN, self.returned)):
            if self.large and value in _OUT_OF_LINE:
                diagnostics.append((option + value, LARGE))
            if self.cet & 2 and value in _LOCAL:
                diagnostics.append((option.rstrip("="), "-fcf-protection"))
        return tuple(diagnostics)

    @property
    def undefined_thunks(self) -> tuple[str, ...]:
        names: list[str] = []
        if self.indirect == "thunk-extern":
            names.extend(("__x86_indirect_thunk_r12", "__x86_indirect_thunk_rax"))
        if self.returned == "thunk-extern":
            names.append("__x86_return_thunk")
        return tuple(names)

    @property
    def target_settings(self) -> dict[str, str]:
        return {
            INDIRECT: self.indirect,
            RETURN: self.returned,
            REGISTER: "[enabled]" if self.register else "[disabled]",
            CS: "[enabled]" if self.cs else "[disabled]",
        }

    @property
    def artifact_key(self) -> tuple[object, ...]:
        if self.conflicts:
            return (1, self.conflicts)
        return (
            0,
            self.indirect,
            self.returned,
            self.effective_cs,
            self.effective_register,
            self.large,
            self.cet,
        )

    @property
    def joint_key(self) -> tuple[object, ...]:
        return (
            *self.artifact_key,
            tuple(self.target_settings.items()),
            self.large,
            self.cet,
        )


_INDIRECTS = tuple((INDIRECT + kind,) for kind in KINDS)
_RETURNS = tuple((RETURN + kind,) for kind in KINDS)
_REGISTERS = ((), (REGISTER,), (NO_REGISTER,))
_PREFIXES = ((), (CS,), (NO_CS,))
_CONTEXTS = (
    (),
    (CET_BRANCH,),
    (CET_RETURN,),
    (CET_FULL,),
    (LARGE,),
    (LARGE, CET_BRANCH),
    (LARGE, CET_RETURN),
    (LARGE, CET_FULL),
)
_BASE = (
    Profile((*indirect, *returned, *register, *prefix))
    for indirect, returned, register, prefix in product(
        ((), *_INDIRECTS), ((), *_RETURNS), _REGISTERS, _PREFIXES
    )
)
_CONTEXT_GRID = (
    Profile((*indirect, *returned, *register, *prefix, *context))
    for indirect, returned, register, prefix, context in product(
        _INDIRECTS,
        _RETURNS,
        _REGISTERS[:2],
        _PREFIXES[:2],
        _CONTEXTS[1:],
    )
)
_MODE_ORDERS = (
    Profile((*first, *last, *other, *tuning))
    for axis, peer in ((_INDIRECTS, _RETURNS), (_RETURNS, _INDIRECTS))
    for (first, last), other, tuning in product(
        permutations(axis, 2), peer, ((), (REGISTER, CS))
    )
)
_CONTEXT_ORDERS = (
    Profile((*first, *last, *other, *context))
    for axis, other in ((_INDIRECTS, _RETURNS[0]), (_RETURNS, _INDIRECTS[0]))
    for (first, last), context in product(
        permutations(axis, 2), ((LARGE,), (CET_RETURN,))
    )
)
_TOGGLE_ORDERS = (
    Profile((*indirect, *returned, *order, *other))
    for axis, peer in (((REGISTER, NO_REGISTER), CS), ((CS, NO_CS), REGISTER))
    for indirect, returned, order, other in product(
        _INDIRECTS, _RETURNS, permutations(axis), ((), (peer,))
    )
)
PROFILES = tuple(
    dict.fromkeys(
        (*_BASE, *_CONTEXT_GRID, *_MODE_ORDERS, *_CONTEXT_ORDERS, *_TOGGLE_ORDERS)
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    chosen: dict[tuple[object, ...], Profile] = {}
    result = {}
    for profile in PROFILES:
        key = profile.artifact_key if artifacts_only else profile.joint_key
        result[profile] = chosen.setdefault(key, profile)
    return result
