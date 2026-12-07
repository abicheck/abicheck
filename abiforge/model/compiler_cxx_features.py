"""Bounded GCC C++ feature overrides and conversion diagnostics."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

from abiforge.model.compiler_cxx_dialects import DIALECTS, Dialect, Profile

STANDARDS = ("-std=c++17", "-std=gnu++17", "-std=c++20", "-std=gnu++20")
CHAR8 = "-fchar8_t"
GNU_KEYWORDS = "-fgnu-keywords"
OPERATOR_NAMES = "-foperator-names"
PERMISSIVE = "-fpermissive"
WERROR = "-Werror"


def _negative(flag: str) -> str:
    return flag[:2] + "no-" + flag[2:]


def _orders(flag: str) -> tuple[Profile, ...]:
    off = _negative(flag)
    return (), (flag,), (off,), (flag, off), (off, flag)


def _enabled(profile: Profile, flag: str, default: bool) -> bool:
    off = _negative(flag)
    return next(
        (item == flag for item in reversed(profile) if item in (flag, off)), default
    )


@dataclass(frozen=True)
class Grammar:
    dialect: Dialect
    char8: bool
    gnu_keywords: bool
    operator_names: bool


def grammar(profile: Profile) -> Grammar:
    dialect = next(DIALECTS[flag] for flag in profile if flag in DIALECTS)
    return Grammar(
        dialect,
        _enabled(profile, CHAR8, dialect.char8),
        _enabled(profile, GNU_KEYWORDS, not dialect.strict),
        _enabled(profile, OPERATOR_NAMES, True),
    )


def conversion(profile: Profile) -> tuple[int, str, str]:
    if not _enabled(profile, PERMISSIVE, False):
        return 1, "error", PERMISSIVE
    if _enabled(profile, WERROR, False):
        return 1, "error", "-Werror=permissive"
    return 0, "warning", PERMISSIVE


def grammar_cover() -> dict[Profile, Profile]:
    selected: dict[Grammar, Profile] = {}
    cover = {}
    for std in STANDARDS:
        for char8, gnu, operator in product(
            *map(_orders, (CHAR8, GNU_KEYWORDS, OPERATOR_NAMES))
        ):
            flags = (*char8, *gnu, *operator)
            orders = ((std, *flags), (*flags, std)) if flags else ((std,),)
            for profile in orders:
                cover[profile] = selected.setdefault(grammar(profile), profile)
    return cover


def conversion_cover() -> dict[Profile, Profile]:
    selected: dict[tuple[int, str, str], Profile] = {}
    cover = {}
    for std, permissive, warning in product(
        STANDARDS, _orders(PERMISSIVE), _orders(WERROR)
    ):
        profile = (std, *permissive, *warning)
        cover[profile] = selected.setdefault(conversion(profile), profile)
    return cover
