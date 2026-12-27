"""Bound the Linux Clang driver choices for the L2 layout and call witnesses."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_enum_widths import ENUM, WCHAR
from abiforge.model.compiler_packing import NO_PACK, PACK

PACK_LIMITS = (0, 1, 2, 3, 4, 8, 16, 32)
INVALID_LIMITS = ("-1", "invalid")
NO_ENUM = "-fno-short-enums"
NO_WCHAR = "-fno-short-wchar"
WIDTH_FLAGS = (ENUM, NO_ENUM, WCHAR, NO_WCHAR)
PACK_NUMERIC = tuple(f"{PACK}={value}" for value in (*PACK_LIMITS, *INVALID_LIMITS))
PACK_FLAGS = (PACK, NO_PACK, *PACK_NUMERIC)
SUPPRESS_UNUSED = "-Wno-unused-command-line-argument"


def _round_up(value: int, alignment: int) -> int:
    return (value + alignment - 1) // alignment * alignment


def _layout(widths: tuple[int, ...], cap: int) -> tuple[int, ...]:
    alignments = tuple(min(cap, width) for width in widths)
    alignment = max(alignments)
    size = 0
    offsets = []
    for width, bound in zip(widths, alignments, strict=True):
        offset = _round_up(size, bound)
        offsets.append(offset)
        size = offset + width
    return (_round_up(size, alignment), alignment, *offsets)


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

    @property
    def numeric_limit(self) -> str | None:
        return next(
            (
                flag.removeprefix(f"{PACK}=")
                for flag in reversed(self.options)
                if flag in PACK_NUMERIC
            ),
            None,
        )

    @property
    def unused_packing_spelling(self) -> bool:
        return self.numeric_limit is not None and any(
            flag in self.options for flag in (PACK, NO_PACK)
        )

    @property
    def refuses(self) -> bool:
        return self.numeric_limit in INVALID_LIMITS or (
            self.unused_packing_spelling
            and "-Werror" in self.options
            and SUPPRESS_UNUSED not in self.options
        )

    def _enabled(self, positive: str, negative: str) -> bool:
        last = next(
            (flag for flag in reversed(self.options) if flag in (positive, negative)),
            None,
        )
        return last == positive

    @property
    def cap(self) -> int:
        # A numeric spelling has priority over the bare pack switch, in
        # either command-line order. Zero selects natural alignment.
        numeric = self.numeric_limit
        if numeric is not None:
            return int(numeric) or 16
        return 1 if self._enabled(PACK, NO_PACK) else 16

    @property
    def enum_width(self) -> int:
        return 1 if self._enabled(ENUM, NO_ENUM) else 4

    @property
    def wchar_width(self) -> int:
        return 2 if self._enabled(WCHAR, NO_WCHAR) else 4

    def layouts(self) -> dict[str, tuple[int, ...]]:
        """Expected sizes, alignments and named field offsets, in source order."""
        cap = self.cap
        return {
            "CallPacket": _layout((1, 4), cap),
            "WidePacket": _layout((1, 16, 1), cap),
            "WidthPacket": _layout((1, self.enum_width, self.wchar_width, 1), cap),
            "PragmaTwo": _layout((1, 4), 2),
            "PragmaOne": _layout((1, 4), 1),
            "PragmaRestored": _layout((1, 4), 2),
            "PragmaDefault": _layout((1, 4), cap),
        }


def _orders() -> tuple[tuple[str, ...], ...]:
    switches = (*PACK_FLAGS, *WIDTH_FLAGS)
    singles_and_pairs = tuple(
        flags for length in range(3) for flags in product(switches, repeat=length)
    )
    pack_precedence = tuple(
        order
        for numeric in PACK_NUMERIC
        for order in permutations((PACK, numeric, NO_PACK))
    )
    width_interactions = tuple(
        order
        for cap, enum, wchar in product(
            PACK_FLAGS[: -len(INVALID_LIMITS)], (ENUM, NO_ENUM), (WCHAR, NO_WCHAR)
        )
        for order in permutations((cap, enum, wchar))
    )
    warning_contexts = tuple(
        (*order, *context)
        for order, context in product(
            (
                (),
                (PACK,),
                *((PACK, opt) for opt in PACK_NUMERIC),
                *((opt, NO_PACK) for opt in PACK_NUMERIC),
            ),
            (("-Werror",), (SUPPRESS_UNUSED,), ("-Werror", SUPPRESS_UNUSED)),
        )
    )
    return (
        *singles_and_pairs,
        *pack_precedence,
        *width_interactions,
        *warning_contexts,
    )


PROFILES = tuple(
    Profile(standard, optimization, options)
    for standard in ("c11", "c++17")
    for optimization, orders in (
        ("-O2", _orders()),
        (
            "-O0",
            (
                (),
                *((flag,) for flag in (*PACK_FLAGS, *WIDTH_FLAGS)),
                *product((f"{PACK}=2",), (ENUM, NO_ENUM), (WCHAR, NO_WCHAR)),
            ),
        ),
    )
    for options in orders
)


def artifact_key(profile: Profile) -> tuple[bool, bool, int, bool, bool] | None:
    """Predict the artifact class for this fixture, excluding diagnostic text."""
    if profile.refuses:
        return None
    return (
        profile.language == "c++",
        profile.optimization == "-O2",
        min(profile.cap, 16),
        profile.enum_width == 1,
        profile.wchar_width == 2,
    )


def artifact_schedule() -> tuple[Profile, ...]:
    representatives = {}
    for profile in PROFILES:
        representatives.setdefault(artifact_key(profile), profile)
    return tuple(representatives.values())


def diagnostic_key(
    profile: Profile,
) -> tuple[
    tuple[bool, bool, int, bool, bool] | None, tuple[bool, ...], bool, str | None
]:
    """Predict the artifact class and ordered Clang diagnostic lines."""
    unused = (
        tuple(flag == PACK for flag in profile.options if flag in (PACK, NO_PACK))
        if profile.unused_packing_spelling and SUPPRESS_UNUSED not in profile.options
        else ()
    )
    numeric = profile.numeric_limit
    invalid = numeric if numeric in INVALID_LIMITS else None
    promoted = bool(unused) and "-Werror" in profile.options
    # A fatal unused-switch error stops the driver before numeric validation.
    return (
        artifact_key(profile),
        unused,
        promoted,
        None if promoted else invalid,
    )


def diagnostic_schedule() -> tuple[Profile, ...]:
    representatives = {}
    for profile in PROFILES:
        representatives.setdefault(diagnostic_key(profile), profile)
    return tuple(representatives.values())
