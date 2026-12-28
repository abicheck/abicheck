# SPDX-License-Identifier: Apache-2.0
"""Flat SysV records of scalars, unsigned bit-fields and zero-width barriers."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from abiforge.model.sysv_aggregate_classification import Scalar
from abiforge.model.sysv_call_allocation import Classified

EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_bit_field_transport.csv"
)
WITNESS = "sysv-bit-field-transport-composition"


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

    def declare(self, index: int) -> str:
        name = "" if self.bits == 0 else f"f{index}"
        width = "" if self.bits is None else f" : {self.bits}"
        return f"{self.scalar.spelling} {name}{width};"


@dataclass(frozen=True)
class Layout:
    size: int
    alignment: int
    fields: tuple[tuple[Field, int], ...]

    @property
    def lane_indices(self) -> tuple[int, ...]:
        return tuple(
            sorted({offset // 64 for field, offset in self.fields if field.width})
        )

    @property
    def transport(self) -> Classified:
        slots = (self.size + 7) // 8
        if slots > 2:
            return Classified(None, slots)
        lanes: dict[int, str] = {}
        for field, start in self.fields:
            if field.width:
                lane = start // 64
                if lanes.get(lane) != "i":
                    lanes[lane] = field.scalar.kind
        return Classified("".join(lanes[i] for i in sorted(lanes)), slots)


def _align_up(size: int, alignment: int) -> int:
    return (size + alignment - 1) // alignment * alignment


def layout(fields: tuple[Field, ...]) -> Layout:
    cursor, alignment = 0, 1
    positions = []
    for field in fields:
        unit = 8 * field.scalar.width
        if (
            field.bits is None
            or field.bits == 0
            or (cursor // unit != (cursor + field.width - 1) // unit)
        ):
            cursor = _align_up(cursor, unit)
        positions.append((field, cursor))
        cursor += field.width
        if field.bits != 0:
            alignment = max(alignment, field.scalar.width)
    return Layout(_align_up((cursor + 7) // 8, alignment), alignment, tuple(positions))


OLD_WIDTH = (Field(Scalar.INT, 7), Field(Scalar.INT, 5))
NEW_WIDTH = (Field(Scalar.INT, 8), Field(Scalar.INT, 5))
_BITS = Field(Scalar.INT, 5)
_DOUBLE = Field(Scalar.DOUBLE)
_FLOAT = Field(Scalar.FLOAT)
_BARRIER = Field(Scalar.LONG, 0)
FIXTURES = {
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


def certified_fixtures(path: Path = EXPORT) -> dict[str, Layout]:
    layouts = {name: layout(fields) for name, fields in FIXTURES.items()}
    expected = []
    for name, record in layouts.items():
        transport = record.transport
        expected.append(
            [
                name,
                str(record.size),
                str(record.alignment),
                transport.payload if transport.payload is not None else "memory",
                str(transport.stack_slots),
                "+".join(f"{start}:{field.width}" for field, start in record.fields),
            ]
        )
    with path.open(newline="", encoding="utf-8") as stream:
        if list(csv.reader(stream)) != expected:
            raise ValueError(
                f"{path}: bit-field positions or transport differ from Lean"
            )
    return layouts
