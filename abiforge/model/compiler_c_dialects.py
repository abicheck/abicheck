"""Declare concrete GCC C dialects and ordered inline and warning trials."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

GNU_INLINE = "-fgnu89-inline"
ISO_INLINE = "-fno-gnu89-inline"
VARIADIC = "-fallow-parameterless-variadic-functions"
NO_VARIADIC = "-fno-allow-parameterless-variadic-functions"
COMPAT_WARNINGS = (
    "c90-c99-compat",
    "c99-c11-compat",
    "c11-c23-compat",
    "c11-c2x-compat",
)
_GROUPS = ("-Wpedantic", "-Werror", "-Wno-error")


@dataclass(frozen=True)
class Dialect:
    version: int | None
    strict: bool

    @property
    def pre_c99(self) -> bool:
        return self.version is None or self.version < 199901

    @property
    def has_typeof_keyword(self) -> bool:
        return not self.strict or self.version == 202000


_STANDARDS = (
    (None, ("c89", "c90", "iso9899:1990"), ("gnu89", "gnu90")),
    (199409, ("iso9899:199409",), ()),
    (199901, ("c99", "c9x", "iso9899:1999", "iso9899:199x"), ("gnu99", "gnu9x")),
    (201112, ("c11", "c1x", "iso9899:2011"), ("gnu11", "gnu1x")),
    (201710, ("c17", "c18", "iso9899:2017", "iso9899:2018"), ("gnu17", "gnu18")),
    (202000, ("c23", "c2x", "iso9899:2024"), ("gnu23", "gnu2x")),
)
DIALECTS = {
    "-ansi": Dialect(None, True),
    "--ansi": Dialect(None, True),
    **{
        f"-std={name}": Dialect(version, strict)
        for version, strict_names, gnu_names in _STANDARDS
        for strict, names in ((True, strict_names), (False, gnu_names))
        for name in names
    },
}


@dataclass(frozen=True)
class Profile:
    options: tuple[str, ...]

    @property
    def language(self) -> str:
        return "c"

    @property
    def flags(self) -> tuple[str, ...]:
        return "-O2", *self.options

    @property
    def name(self) -> str:
        return "+".join(self.flags)

    @property
    def dialect(self) -> Dialect:
        return next(
            (DIALECTS[flag] for flag in reversed(self.options) if flag in DIALECTS),
            DIALECTS["-std=gnu17"],
        )

    @property
    def inline_mode(self) -> str:
        """Predict the effective dialect rule or an unsupported override."""
        mode = next(
            (
                flag
                for flag in reversed(self.options)
                if flag in (GNU_INLINE, ISO_INLINE)
            ),
            None,
        )
        if mode == ISO_INLINE and self.dialect.pre_c99:
            return "rejected"
        return "gnu" if mode == GNU_INLINE or self.dialect.pre_c99 else "iso"

    @property
    def refusal(self) -> str | None:
        if any(
            flag in ("-Werror=c11-c2x-compat", "-Wno-error=c11-c2x-compat")
            for flag in self.options
        ):
            return "is not an option that controls warnings"
        if self.inline_mode == "rejected":
            return "only supported in GNU99 or C99 mode"
        return None


def _warning_trials(warning: str) -> tuple[tuple[str, ...], ...]:
    flags = tuple(
        f"-W{prefix}{warning}" for prefix in ("", "no-", "error=", "no-error=")
    )
    return (
        *((flag,) for flag in flags),
        *product(flags, repeat=2),
        *product(flags, _GROUPS),
        *product(_GROUPS, flags),
    )


_INLINE_FLAGS = (GNU_INLINE, ISO_INLINE)
_STANDARDS_AND_INLINE = (*DIALECTS, *_INLINE_FLAGS)
_WARNING_PROFILES = ("-std=c90", "-std=c99", "-std=c11", "-std=gnu11", "-std=c23")
PROFILES = tuple(
    dict.fromkeys(
        (
            *(
                Profile(order)
                for length in range(3)
                for order in product(_STANDARDS_AND_INLINE, repeat=length)
            ),
            *(
                Profile(order)
                for standard in DIALECTS
                for pair in product(_INLINE_FLAGS, repeat=2)
                for order in (
                    (standard, *pair),
                    (*pair, standard),
                    (pair[0], standard, pair[1]),
                )
            ),
            *(
                Profile((standard, *order))
                for standard, warning in product(_WARNING_PROFILES, COMPAT_WARNINGS)
                for order in _warning_trials(warning)
            ),
            *(
                Profile((standard, group))
                for standard, group in product(_WARNING_PROFILES, _GROUPS)
            ),
            *(
                Profile((standard, *order))
                for standard, mode in product(
                    _WARNING_PROFILES, (VARIADIC, NO_VARIADIC)
                )
                for order in (
                    (mode,),
                    (mode, "-Wc11-c23-compat"),
                    (mode, "-Werror=c11-c23-compat"),
                )
            ),
        )
    )
)
