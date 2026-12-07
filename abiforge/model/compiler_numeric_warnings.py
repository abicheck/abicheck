"""Bound GNU C and C++ numeric warning, severity and overflow selectors."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

CONVERSION = "conversion"
FLOAT = "float-conversion"
SIGN = "sign-conversion"
ARITH = "arith-conversion"
PROMOTION = "double-promotion"
EQUALITY = "float-equal"
OVERFLOW = "overflow"
STRICT = "strict-overflow"
NUMERIC_WARNINGS = (CONVERSION, FLOAT, SIGN, ARITH, PROMOTION, EQUALITY, OVERFLOW)
STRICT_LEVELS = tuple(range(6))
LANGUAGES = ("c", "c++")
LEVELS = ("-O0", "-O2")
WRAP = "-fwrapv"
NO_WRAP = "-fno-wrapv"
TRAP = "-ftrapv"
NO_TRAP = "-fno-trapv"
ASSUME = "-fstrict-overflow"
NO_ASSUME = "-fno-strict-overflow"
GENERAL = ("-Werror", "-Wno-error")

Diagnostic = tuple[str, str, str]


def warning_flags(warning: str) -> tuple[str, ...]:
    return (
        f"-W{warning}",
        f"-Wno-{warning}",
        f"-Werror={warning}",
        f"-Wno-error={warning}",
    )


def ordered_pairs(flags: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in flags), *permutations(flags, 2))


def _level_warning(level: int) -> str:
    return f"-W{STRICT}={level}"


def strict_level_value(value: str) -> int | None:
    notation = "d"
    if value.lower().startswith(("0b", "0x")):
        notation, value = value[1].lower(), value[2:]
    if not value:
        return None
    digits = value.lstrip("0") or "0"
    return next(
        (level for level in STRICT_LEVELS if format(level, notation) == digits), None
    )


@dataclass(frozen=True)
class Profile:
    language: str = "c"
    optimization: str = "-O2"
    warnings: tuple[str, ...] = ()
    overflow: tuple[str, ...] = ()

    @property
    def standard(self) -> str:
        return "-std=c11" if self.language == "c" else "-std=c++17"

    @property
    def flags(self) -> tuple[str, ...]:
        return self.standard, self.optimization, *self.warnings, *self.overflow

    @property
    def name(self) -> str:
        return "+".join(self.flags)

    @property
    def arithmetic(self) -> str:
        mode = "assume"
        for option in self.overflow:
            if option in (WRAP, NO_ASSUME):
                mode = "wrap"
            elif option == TRAP:
                mode = "trap"
            elif option == ASSUME or (option == NO_WRAP and mode == "wrap"):
                mode = "assume"
            elif option == NO_TRAP and mode == "trap":
                mode = "assume"
        return mode

    @property
    def diagnostics(self) -> tuple[Diagnostic, ...]:
        implied = (FLOAT, SIGN) if self.language == "c" else (FLOAT,)
        enabled = {OVERFLOW: True}
        local_error: dict[str, bool] = {}
        global_error = False
        strict_level = 0
        for flag in self.warnings:
            if flag in GENERAL:
                global_error = flag == "-Werror"
                continue
            if flag in ("-Wall", "-Wextra"):
                continue
            if flag.startswith(f"-W{STRICT}="):
                strict_level = int(flag.partition("=")[2])
                continue
            if flag.startswith(("-Werror=", "-Wno-error=")):
                setting, _, warning = flag.partition("=")
                promotes = setting == "-Werror"
                local_error[warning] = promotes
                if promotes:
                    enabled[warning] = True
                    if warning == CONVERSION:
                        local_error.update(
                            dict.fromkeys(set(implied) - enabled.keys(), True)
                        )
                    if warning == STRICT:
                        strict_level = 1
                continue
            disabled = flag.startswith("-Wno-")
            warning = flag[5:] if disabled else flag[2:]
            enabled[warning] = not disabled
            if warning == STRICT:
                strict_level = int(not disabled)

        conversion = enabled.get(CONVERSION, False)
        emitted: list[tuple[str, str]] = []
        for case, warning, active in (
            ("promote", PROMOTION, enabled.get(PROMOTION, False)),
            ("narrow", FLOAT, enabled.get(FLOAT, conversion)),
            ("equal", EQUALITY, enabled.get(EQUALITY, False)),
            ("change_sign", SIGN, enabled.get(SIGN, conversion and SIGN in implied)),
            ("arithmetic", ARITH, conversion and enabled.get(ARITH, False)),
            ("integer_narrow", CONVERSION, conversion),
            ("constant_overflow", OVERFLOW, enabled[OVERFLOW]),
        ):
            if active:
                emitted.append((case, warning))
        if self.arithmetic == "assume":
            if strict_level >= 4:
                emitted += [("strict_four", STRICT)] * (
                    1 if self.language == "c" else 2
                )
            if strict_level >= 5:
                emitted += [("strict_five", STRICT)] * (
                    1 if self.language == "c" else 3
                )
        return tuple(
            sorted(
                (
                    "error" if local_error.get(warning, global_error) else "warning",
                    warning,
                    case,
                )
                for case, warning in emitted
            )
        )

    @property
    def artifact_key(self) -> tuple[str, ...]:
        if any(kind == "error" for kind, _, _ in self.diagnostics):
            return ()
        return self.language, self.optimization, self.arithmetic


_ORDINARY = (
    ("-Wall",),
    ("-Wextra",),
    ("-Wall", "-Wextra"),
    *(
        order
        for warning in NUMERIC_WARNINGS
        for order in ordered_pairs((*warning_flags(warning), *GENERAL))
    ),
)
_NESTED = tuple(
    order
    for member in (FLOAT, SIGN, ARITH)
    for parent, own in product(warning_flags(CONVERSION), warning_flags(member))
    for order in permutations((parent, own))
)
_STRICT_WARNING = (
    *warning_flags(STRICT),
    *(_level_warning(level) for level in STRICT_LEVELS),
)
_STRICT_ORDERS = (
    *ordered_pairs((*warning_flags(STRICT), *GENERAL)),
    *((_level_warning(level),) for level in STRICT_LEVELS),
    *(
        order
        for level, option in product(STRICT_LEVELS, (*warning_flags(STRICT), *GENERAL))
        for order in permutations((_level_warning(level), option))
    ),
)
_OVERFLOW_ORDERS = (
    (),
    *((flag,) for flag in (WRAP, NO_WRAP, TRAP, NO_TRAP, ASSUME, NO_ASSUME)),
    *(
        order
        for pair in (
            (WRAP, NO_WRAP),
            (TRAP, NO_TRAP),
            (WRAP, TRAP),
            (WRAP, ASSUME),
            (ASSUME, NO_ASSUME),
        )
        for order in permutations(pair)
    ),
)

PROFILES = tuple(
    dict.fromkeys(
        (
            *(
                Profile(*axes)
                for axes in product(
                    LANGUAGES, LEVELS, (*_ORDINARY, *_NESTED, *_STRICT_ORDERS)
                )
            ),
            *(
                Profile(lang, opt, warning, flags)
                for lang, opt, warning, flags in product(
                    LANGUAGES,
                    LEVELS,
                    ((), *((flag,) for flag in _STRICT_WARNING)),
                    _OVERFLOW_ORDERS,
                )
            ),
            *(
                Profile(lang, "-O2", ("-Wstrict-overflow=5", "-Werror"), flags)
                for lang, flags in product(LANGUAGES, _OVERFLOW_ORDERS)
            ),
        )
    )
)


def minimum_cover(*, artifacts_only: bool = False) -> dict[Profile, Profile]:
    first: dict[tuple[object, ...], Profile] = {}
    result = {}
    for profile in PROFILES:
        key: tuple[object, ...] = profile.artifact_key
        if not artifacts_only:
            key = (profile.diagnostics, *key)
        result[profile] = first.setdefault(key, profile)
    return result
