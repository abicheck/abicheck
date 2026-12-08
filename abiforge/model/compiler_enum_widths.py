"""Declare GCC enum and wide-character representation and diagnostic domains."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import product

ENUM = "-fshort-enums"
WCHAR = "-fshort-wchar"
RETIRED = "-fenum-int-equiv"
ORDINARY_ENUMS = (
    ("ByteRange", 1, 7),
    ("AboveByte", 2, 7),
    ("ShortRange", 2, 7),
    ("AboveShort", 4, 7),
    ("SignedByte", 1, 5),
    ("BelowSignedByte", 2, 5),
)
# DWARF gives signed and unsigned character bases their own encodings.
_CHAR_ENCODING = {5: 6, 7: 8}
_STANDARDS = ("c11", "c23", "c++17", "c++20")
_COMMON_WARNINGS = ("enum-compare", "enum-conversion", "sign-compare")
_C_WARNINGS = ("enum-int-mismatch",)
_CPP_WARNINGS = (
    "deprecated-enum-enum-conversion",
    "deprecated-enum-float-conversion",
    "elaborated-enum-base",
)
_WARNING_GROUPS = ("-Wall", "-Wextra", "-Werror", "-Wno-error")


def _switches(option: str) -> tuple[str, str]:
    return option, "-fno-" + option[2:]


def _toggles(warning: str) -> tuple[str, ...]:
    return tuple(
        f"-W{prefix}{warning}" for prefix in ("", "no-", "error=", "no-error=")
    )


@dataclass(frozen=True)
class Profile:
    standard: str
    optimization: str
    options: tuple[str, ...]

    @property
    def language(self) -> str:
        return "c++" if self.standard.startswith("c++") else "c"

    @property
    def flags(self) -> tuple[str, ...]:
        return f"-std={self.standard}", self.optimization, *self.options

    @property
    def name(self) -> str:
        return "+".join(self.flags)

    def enabled(self, option: str) -> bool:
        switches = _switches(option)
        return next(
            (flag == option for flag in reversed(self.options) if flag in switches),
            False,
        )

    @property
    def has_fixed_enum(self) -> bool:
        return self.standard != "c11"

    @property
    def enum_shapes(self) -> dict[str, tuple[int, int]]:
        """Predict byte widths and DWARF signed/unsigned encodings."""
        short = self.enabled(ENUM)
        shapes = {
            name: (
                (width, _CHAR_ENCODING[encoding] if width == 1 else encoding)
                if short
                else (4, encoding)
            )
            for name, width, encoding in ORDINARY_ENUMS
        }
        if self.has_fixed_enum:
            shapes["FixedEnum"] = (4, 7)
        return shapes

    @property
    def packet(self) -> tuple[int, int, int, int, int]:
        """Predict size, alignment, and the three non-leading offsets."""
        enum_width = self.enum_shapes["ByteRange"][0]
        wchar = 2 if self.enabled(WCHAR) else 4
        alignment = max(enum_width, wchar)
        letter = (2 * enum_width + wchar - 1) // wchar * wchar
        tail = letter + wchar
        size = (tail + alignment) // alignment * alignment
        return size, alignment, enum_width, letter, tail


_WIDTH_FLAGS = (*_switches(ENUM), *_switches(WCHAR))
_WIDTH_ORDERS: tuple[tuple[str, ...], ...] = tuple(
    order for length in range(3) for order in product(_WIDTH_FLAGS, repeat=length)
)
_LAYOUTS = ((), (ENUM,), (WCHAR,), (ENUM, WCHAR))
_LAYOUT_CONTEXTS = ((), ("-Wall", "-Wextra"), ("-Werror",))


def _warning_trials(warning: str) -> tuple[tuple[str, ...], ...]:
    flags = _toggles(warning)
    return (
        *((flag,) for flag in flags),
        *product(flags, repeat=2),
        *product(flags, _WARNING_GROUPS),
        *((group, flag) for flag, group in product(flags, _WARNING_GROUPS)),
    )


def _warning_orders(standard: str) -> tuple[tuple[str, ...], ...]:
    warnings = _COMMON_WARNINGS + (
        _CPP_WARNINGS if standard.startswith("c++") else _C_WARNINGS
    )
    return (
        *_LAYOUT_CONTEXTS,
        *((group,) for group in _WARNING_GROUPS),
        *(order for warning in warnings for order in _warning_trials(warning)),
        *(
            order
            for flag in _toggles("enum-int-mismatch")
            for order in ((flag, ENUM), (ENUM, flag), (flag, ENUM, "-fno-short-enums"))
        ),
        *(
            order
            for flag in _switches(RETIRED)
            for order in (
                (flag,),
                (flag, "-Werror"),
                ("-Werror", flag),
                (flag, ENUM),
                (ENUM, flag),
                (flag, WCHAR),
            )
        ),
    )


PROFILES = tuple(
    dict.fromkeys(
        (
            *(
                Profile(standard, optimization, (*widths, *context))
                for standard, optimization, widths, context in product(
                    _STANDARDS, ("-O0", "-O2"), _WIDTH_ORDERS, _LAYOUT_CONTEXTS
                )
            ),
            *(
                Profile(standard, "-O2", options)
                for standard in _STANDARDS
                for options in _warning_orders(standard)
            ),
            *(
                Profile(standard, "-O2", (*widths, *options))
                for standard, widths in product(_STANDARDS, _LAYOUTS[1:])
                for warning in (*_COMMON_WARNINGS, *_C_WARNINGS)
                for options in (
                    *((flag,) for flag in _toggles(warning)),
                    ("-Werror", f"-Wno-error={warning}"),
                )
            ),
        )
    )
)
