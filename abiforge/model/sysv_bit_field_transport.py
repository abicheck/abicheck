# SPDX-License-Identifier: Apache-2.0
"""SysV records of scalars, unsigned bit-fields and zero-width barriers."""

from __future__ import annotations

import csv
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from abiforge.model.sysv_aggregate_classification import Scalar
from abiforge.model.sysv_call_allocation import Classified

EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_bit_field_transport.csv"
)
WITNESS = "sysv-bit-field-transport-composition"
NESTED_EXPORT = EXPORT.with_name("sysv_nested_bit_fields.csv")
NESTED_WITNESS = "sysv-nested-bit-field-transport"
PACKED_EXPORT = EXPORT.with_name("sysv_packed_bit_fields.csv")
PACKED_WITNESS = "sysv-packed-bit-field-transport"


@dataclass(frozen=True)
class Field:
    scalar: Scalar
    bits: int | None = None

    def __post_init__(self) -> None:
        if self.bits is not None and (
            self.scalar.kind != "i" or not 0 <= self.bits <= 8 * self.scalar.width
        ):
            raise ValueError("bit-field width must fit its unsigned storage type")

    @property
    def width(self) -> int:
        return 8 * self.scalar.width if self.bits is None else self.bits

    def declare(self, name: str) -> str:
        name = "" if self.bits == 0 else name
        width = "" if self.bits is None else f" : {self.bits}"
        return f"{self.scalar.spelling} {name}{width};"


@dataclass(frozen=True)
class Group:
    members: tuple[Item, ...]
    count: int = 1

    def __post_init__(self) -> None:
        if self.count < 1:
            raise ValueError("a nested record array needs a positive count")

    def declare(self, name: str) -> str:
        suffix = f"[{self.count}]" if self.count > 1 else ""
        return f"struct {{ {declare_members(self.members)} }} {name}{suffix};"


Item = Field | Group


def declare_members(items: tuple[Item, ...]) -> str:
    return " ".join(item.declare(f"f{i}") for i, item in enumerate(items))


@dataclass(frozen=True)
class PlacedField:
    field: Field
    start: int
    path: str

    def lanes(self) -> range:
        if not self.field.width:
            return range(0)
        return range(self.start // 64, (self.start + self.field.width - 1) // 64 + 1)


@dataclass(frozen=True)
class Layout:
    size: int
    alignment: int
    fields: tuple[PlacedField, ...]

    @property
    def lane_indices(self) -> tuple[int, ...]:
        return tuple(sorted({lane for leaf in self.fields for lane in leaf.lanes()}))

    @property
    def transport(self) -> Classified:
        slots = (self.size + 7) // 8
        if slots > 2 or any(
            leaf.field.bits is None and leaf.start % (8 * leaf.field.scalar.width)
            for leaf in self.fields
        ):
            return Classified(None, slots)
        lanes: dict[int, str] = {}
        for leaf in self.fields:
            for lane in leaf.lanes():
                if lanes.get(lane) != "i":
                    lanes[lane] = leaf.field.scalar.kind
        return Classified("".join(lanes[i] for i in sorted(lanes)), slots)


def _align_up(size: int, alignment: int) -> int:
    return (size + alignment - 1) // alignment * alignment


def layout(items: tuple[Item, ...], *, packed: bool = False) -> Layout:
    cursor, alignment = 0, 1
    positions: list[PlacedField] = []
    for index, field in enumerate(items):
        name = f"f{index}"
        if isinstance(field, Group):
            if packed:
                raise ValueError(
                    "packed nesting is outside the certified bit-field model"
                )
            child = layout(field.members)
            cursor = _align_up(cursor, 8 * child.alignment)
            for i in range(field.count):
                prefix = name if field.count == 1 else f"{name}[{i}]"
                start = cursor + 8 * i * child.size
                positions.extend(
                    PlacedField(leaf.field, start + leaf.start, f"{prefix}.{leaf.path}")
                    for leaf in child.fields
                )
            cursor += 8 * child.size * field.count
            alignment = max(alignment, child.alignment)
            continue
        unit = 8 * field.scalar.width
        if field.bits is None:
            cursor = _align_up(cursor, 8 if packed else unit)
        elif field.bits == 0 or (
            not packed and cursor // unit != (cursor + field.width - 1) // unit
        ):
            cursor = _align_up(cursor, unit)
        positions.append(PlacedField(field, cursor, name))
        cursor += field.width
        if not packed and field.bits != 0:
            alignment = max(alignment, field.scalar.width)
    if not any(leaf.field.width for leaf in positions):
        raise ValueError("a record must contain a nonempty member")
    return Layout(_align_up((cursor + 7) // 8, alignment), alignment, tuple(positions))


OLD_WIDTH = (Field(Scalar.INT, 7), Field(Scalar.INT, 5))
NEW_WIDTH = (Field(Scalar.INT, 8), Field(Scalar.INT, 5))
_BITS = Field(Scalar.INT, 5)
_DOUBLE = Field(Scalar.DOUBLE)
_FLOAT = Field(Scalar.FLOAT)
_BARRIER = Field(Scalar.LONG, 0)
FIXTURES: dict[str, tuple[Item, ...]] = {
    "same-word": OLD_WIDTH,
    "width-edit": NEW_WIDTH,
    "mixed-base": (Field(Scalar.BYTE, 7), Field(Scalar.HALF, 10)),
    "next-integer-lane": (Field(Scalar.LONG, 61), Field(Scalar.INT, 6)),
    "integer-float": (_BITS, _FLOAT),
    "integer-sse": (_BITS, _DOUBLE),
    "sse-integer": (_DOUBLE, _BITS),
    "barrier-tail": (_FLOAT, _BARRIER),
    "barrier-middle": (_FLOAT, _BARRIER, _FLOAT),
    "stack-three": (_BITS, _DOUBLE, _DOUBLE),
    "stack-four": (_BITS, _DOUBLE, _DOUBLE, _DOUBLE),
}

_INTEGER = Field(Scalar.INT)
_WIDE = Field(Scalar.LONG, 6)
NESTED_FIXTURES: dict[str, tuple[Item, ...]] = {
    "nested-integer": (Group((_BITS,)),),
    "shifted-integer-integer": (_INTEGER, Group((_FLOAT, _BITS))),
    "shifted-integer-sse": (_INTEGER, Group((_BITS, _FLOAT))),
    "nested-sse-integer": (_DOUBLE, Group((_BITS,))),
    "child-sse": (Group((_FLOAT, _BARRIER)),),
    "array-sse": (Group((_FLOAT, _BARRIER), 2),),
    "array-integer": (Group((_BITS,), 2),),
    "array-stack-three": (Group((_WIDE,), 3),),
    "array-stack-four": (Group((_WIDE,), 4),),
    "child-tail-padding": (Group((_BITS, _BARRIER)), _BITS),
    "deeply-nested": (_INTEGER, Group((Group((_BITS,)), _FLOAT))),
}

_FULL = Field(Scalar.LONG, 64)
_TAIL = Field(Scalar.INT, 3)
PACKED_ALIGNED = (Field(Scalar.LONG, 31), _FLOAT, _TAIL, _BARRIER)
PACKED_UNALIGNED = (Field(Scalar.LONG, 33), _FLOAT, _TAIL, _BARRIER)
PACKED_FIXTURES: dict[str, tuple[Item, ...]] = {
    "mixed-units": (Field(Scalar.BYTE, 7), Field(Scalar.HALF, 10)),
    "cross-eightbytes": (Field(Scalar.LONG, 61), Field(Scalar.INT, 6)),
    "integer-float": (_FLOAT, _BITS),
    "aligned-integer-sse": (_FULL, _DOUBLE),
    "sse-integer": (_DOUBLE, _BITS),
    "barrier-tail": (_FLOAT, _BARRIER),
    "barrier-middle": (_FLOAT, _BARRIER, _FLOAT),
    "unaligned-float": (_BITS, _FLOAT),
    "unaligned-double": (_BITS, _DOUBLE),
    "stack-three": (_FULL, _DOUBLE, _DOUBLE),
    "stack-four": (_FULL, _DOUBLE, _DOUBLE, _DOUBLE),
    "aligned-edit": PACKED_ALIGNED,
    "unaligned-edit": PACKED_UNALIGNED,
}


def certified_fixtures(
    path: Path = EXPORT,
    fixtures: Mapping[str, tuple[Item, ...]] = FIXTURES,
    *,
    packed: bool = False,
) -> dict[str, Layout]:
    layouts = {name: layout(fields, packed=packed) for name, fields in fixtures.items()}
    with path.open(newline="", encoding="utf-8") as stream:
        if list(csv.reader(stream)) != [
            _row(name, record) for name, record in layouts.items()
        ]:
            raise ValueError(
                f"{path}: bit-field positions or transport differ from Lean"
            )
    return layouts


def _row(name: str, record: Layout) -> list[str]:
    transport = record.transport
    return [
        name,
        str(record.size),
        str(record.alignment),
        transport.payload if transport.payload is not None else "memory",
        str(transport.stack_slots),
        "+".join(f"{leaf.start}:{leaf.field.width}" for leaf in record.fields),
    ]


def certified_basis(path: Path, layouts: Mapping[str, Layout]) -> tuple[str, ...]:
    with path.open(newline="", encoding="utf-8") as stream:
        rows = list(csv.reader(stream))
    names: list[str] = []
    for row in rows:
        if not row or row[0] not in layouts or row != _row(row[0], layouts[row[0]]):
            raise ValueError(
                f"{path}: representative differs from its certified fixture"
            )
        names.append(row[0])
    if not names or len(names) != len(set(names)):
        raise ValueError(f"{path}: expected a nonempty set of distinct representatives")
    return tuple(names)
