"""Declare GCC packing, pragma, and diagnostic precedence domains."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

PACK = "-fpack-struct"
NO_PACK = "-fno-pack-struct"
PACK_LEVELS = (1, 2, 4, 8, 16)
PACK_FLAGS = (PACK, NO_PACK, *(f"{PACK}={level}" for level in PACK_LEVELS))
WARNINGS = (
    "-Wpadded",
    "-Wpacked",
    "-Wpacked-bitfield-compat",
    "-Wpacked-not-aligned",
    "-Waddress-of-packed-member",
    "-Wpragmas",
    "-Wunknown-pragmas",
)
RECORDS = (
    "Ordinary",
    "Wide",
    "LocalTwo",
    "LocalOne",
    "RestoredTwo",
    "RestoredGlobal",
    "ExplicitPacked",
)
_SEVERITIES = ("-Werror", "-Wno-error")


def _orders(flags: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return ((), *((flag,) for flag in flags), *permutations(flags, 2))


def _warning_flags(warning: str) -> tuple[str, ...]:
    return tuple(
        "-W" + prefix + warning[2:] for prefix in ("", "no-", "error=", "no-error=")
    )


def _round_up(size: int, alignment: int) -> int:
    return (size + alignment - 1) // alignment * alignment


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
    def forced(self) -> bool:
        switch = next(
            (flag for flag in reversed(self.options) if flag in (PACK, NO_PACK)),
            NO_PACK,
        )
        return switch == PACK

    def layouts(self) -> dict[str, tuple[int, int, int, int]]:
        """Return size, alignment and both non-leading field offsets."""
        bound = next(
            (
                int(flag.partition("=")[2])
                for flag in reversed(self.options)
                if flag.startswith(PACK + "=")
            ),
            16,
        )
        global_cap = 1 if self.forced else bound
        two_cap = 1 if self.forced else 2
        caps = (global_cap, global_cap, two_cap, 1, two_cap, global_cap, 1)
        sizes = (4, 16, 4, 4, 4, 4, 4)
        shapes = {}
        for record, cap, field_size in zip(RECORDS, caps, sizes, strict=True):
            alignment = min(cap, field_size)
            tail = alignment + field_size
            shapes[record] = (
                _round_up(tail + 1, alignment),
                alignment,
                alignment,
                tail,
            )
        return shapes


_PACK_ORDERS = (
    *_orders(PACK_FLAGS),
    *((flag, flag) for flag in PACK_FLAGS),
    *(
        order
        for level in PACK_LEVELS
        for order in permutations((PACK, NO_PACK, f"{PACK}={level}"))
    ),
)
_PACK_CONTEXTS = ((), WARNINGS, ("-Wno-pragmas",), ("-Werror=pragmas",))
_WARNING_ORDERS = tuple(
    order
    for warning in WARNINGS
    for order in _orders((*_warning_flags(warning), *_SEVERITIES))
)
_PACKED_WARNING_ORDERS = (
    *((flag,) for warning in WARNINGS for flag in _warning_flags(warning)),
    *(
        order
        for warning, severity in product(
            ("-Wpragmas", "-Wpacked-bitfield-compat", "-Waddress-of-packed-member"),
            _SEVERITIES,
        )
        for order in ((warning, severity), (severity, warning))
    ),
)

PROFILES = tuple(
    dict.fromkeys(
        (
            *(
                Profile(language, "-O2", (*packing, *warnings))
                for language, packing, warnings in product(
                    ("c", "c++"), _PACK_ORDERS, _PACK_CONTEXTS
                )
            ),
            *(
                Profile(language, "-O0", packing)
                for language, packing in product(("c", "c++"), _PACK_ORDERS)
            ),
            *(
                Profile(language, "-O2", warnings)
                for language, warnings in product(("c", "c++"), _WARNING_ORDERS)
            ),
            *(
                Profile(language, "-O2", (packing, *warnings))
                for language, packing, warnings in product(
                    ("c", "c++"), (PACK, f"{PACK}=1"), _PACKED_WARNING_ORDERS
                )
            ),
        )
    )
)
