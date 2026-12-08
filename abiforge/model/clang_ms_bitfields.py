"""Model Clang's SysV and Microsoft bit-field allocation rules on Linux AMD64."""

from __future__ import annotations

from dataclasses import dataclass
from itertools import permutations, product

from abiforge.model.compiler_packing import NO_PACK, PACK
from abiforge.model.layout_model import Layout, Member, Record

MS = "-mms-bitfields"
NO_MS = "-mno-ms-bitfields"
PACK_ZERO = f"{PACK}=0"
PACK_ONE = f"{PACK}=1"
_SIZES = {"unsigned char": 8, "unsigned short": 16, "unsigned": 32}

_A = Member("first", "unsigned char", width=3)
_B = Member("second", "unsigned", width=5)
_NARROW_B = Member("second", "unsigned char", width=5)
_TAIL = Member("tail", "unsigned char")
_BARRIER = Member(None, "unsigned", width=0)
RECORDS = (
    Record("struct", "Mixed", (_A, _B, _TAIL)),
    Record(
        "struct", "Medium", (_A, Member("second", "unsigned short", width=5), _TAIL)
    ),
    Record("struct", "SameUnit", (Member("first", "unsigned", width=3), _B, _TAIL)),
    Record(
        "struct",
        "CrossByte",
        (Member("first", "unsigned char", width=7), _NARROW_B, _TAIL),
    ),
    Record("struct", "BitBarrier", (_A, _BARRIER, _NARROW_B, _TAIL)),
    Record(
        "struct",
        "ScalarBarrier",
        (Member("first", "unsigned char"), _BARRIER, _NARROW_B, _TAIL),
    ),
    Record(
        "struct",
        "ScalarControl",
        (Member("first", "unsigned char"), Member("second", "unsigned"), _TAIL),
    ),
)


def _round_up(bits: int, alignment: int) -> int:
    return (bits + alignment - 1) // alignment * alignment


def _sysv(record: Record, maximum: int) -> Layout:
    cursor = 0
    alignment = 8
    offsets = {}
    widths = {}
    for member in record.members:
        base = _SIZES[member.ctype]
        field_alignment = min(base, maximum)
        if member.name is None:
            cursor = _round_up(cursor, base)
            continue
        alignment = max(alignment, field_alignment)
        if member.width is None:
            cursor = _round_up(cursor, field_alignment)
        elif maximum != 8 and cursor // base != (cursor + member.width - 1) // base:
            cursor = _round_up(cursor, base)
        offsets[member.name] = cursor
        if member.width is None:
            cursor += base
        else:
            widths[member.name] = member.width
            cursor += member.width
    return Layout(_round_up(cursor, alignment), alignment, offsets, widths)


def _microsoft(record: Record, maximum: int) -> Layout:
    end = 0
    alignment = 8
    unit_size = used = 0
    offsets = {}
    widths = {}
    for member in record.members:
        base = _SIZES[member.ctype]
        field_alignment = min(base, maximum)
        if member.name is None:
            # Clang uses the barrier's natural alignment after a bit-field
            # run, even for the packed record's own alignment. A preceding
            # ordinary member leaves no storage unit for it to terminate.
            if unit_size:
                alignment = max(alignment, base)
                end = _round_up(end, base)
            unit_size = used = 0
            continue
        alignment = max(alignment, field_alignment)
        if member.width is None:
            offsets[member.name] = _round_up(end, field_alignment)
            end = offsets[member.name] + base
            unit_size = used = 0
            continue
        if unit_size != base or used + member.width > base:
            end = _round_up(end, field_alignment) + base
            unit_size, used = base, 0
        offsets[member.name] = end - unit_size + used
        widths[member.name] = member.width
        used += member.width
    return Layout(_round_up(end, alignment), alignment, offsets, widths)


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

    def _last(self, *choices: str) -> str | None:
        return next((flag for flag in reversed(self.options) if flag in choices), None)

    @property
    def microsoft(self) -> bool:
        return self._last(MS, NO_MS) == MS

    @property
    def packed(self) -> bool:
        numeric = self._last(PACK_ZERO, PACK_ONE)
        if numeric is not None:
            return numeric == PACK_ONE
        return self._last(PACK, NO_PACK) == PACK

    def layouts(self) -> dict[str, Layout]:
        rule = _microsoft if self.microsoft else _sysv
        maximum = 8 if self.packed else 32
        return {record.name: rule(record, maximum) for record in RECORDS}


_OPTIONS = (MS, NO_MS, PACK, NO_PACK, PACK_ZERO, PACK_ONE)
_ORDERS = (
    *(row for size in range(3) for row in product(_OPTIONS, repeat=size)),
    *(
        row
        for pack in (PACK, NO_PACK, PACK_ZERO, PACK_ONE)
        for row in permutations((MS, NO_MS, pack))
    ),
)
PROFILES = tuple(
    Profile(standard, optimization, options)
    for standard, optimization, options in product(
        ("c11", "c++17"), ("-O0", "-O2"), _ORDERS
    )
)
