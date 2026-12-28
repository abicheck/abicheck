# SPDX-License-Identifier: Apache-2.0
"""Scalar records, arrays and natural unions under the SysV AMD64 ABI."""

from __future__ import annotations

import csv
from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum
from itertools import product
from pathlib import Path

from abiforge.model.sysv_call_allocation import Arg, Classified, State, allocate

EXPORT = (
    Path(__file__).resolve().parents[2]
    / "formal/fixtures/sysv_aggregate_classification.csv"
)
PACKED_EXPORT = EXPORT.with_name("sysv_packed_aggregate_classification.csv")
WITNESS = "sysv-recursive-aggregate-classification"
PACKED_WITNESS = "sysv-packed-aggregate-classification"
RETURN_EXPORT = EXPORT.with_name("sysv_aggregate_return.csv")
RETURN_WITNESS = "sysv-aggregate-return-composition"
UNION_EXPORT = EXPORT.with_name("sysv_union_aggregate_classification.csv")
UNION_RETURN_EXPORT = EXPORT.with_name("sysv_union_aggregate_return.csv")
UNION_WITNESS = "sysv-union-transport-composition"


class Scalar(Enum):
    BYTE = ("unsigned char", 1, "i")
    HALF = ("unsigned short", 2, "i")
    INT = ("unsigned int", 4, "i")
    LONG = ("unsigned long", 8, "i")
    FLOAT = ("float", 4, "s")
    DOUBLE = ("double", 8, "s")

    def __init__(self, spelling: str, width: int, kind: str):
        self.spelling = spelling
        self.width = width
        self.kind = kind


@dataclass(frozen=True)
class Record:
    fields: tuple[Type, ...]
    packed: bool = False


@dataclass(frozen=True)
class Array:
    count: int
    element: Type


@dataclass(frozen=True)
class Union:
    fields: tuple[Type, ...]


Aggregate = Record | Union
Type = Scalar | Aggregate | Array
PathStep = str | int
ActivePaths = frozenset[tuple[PathStep, ...]]


def active_paths(ty: Type) -> tuple[ActivePaths, ...]:
    if isinstance(ty, Scalar):
        return (frozenset({()}),)
    members: tuple[tuple[PathStep, Type], ...]
    if isinstance(ty, Array):
        members = tuple((i, ty.element) for i in range(ty.count))
    else:
        members = tuple((f"f{i}", field) for i, field in enumerate(ty.fields))
    choices = tuple(
        tuple(
            frozenset((key, *path) for path in group) for group in active_paths(child)
        )
        for key, child in members
    )
    if isinstance(ty, Union):
        return tuple(group for alternative in choices for group in alternative)
    return tuple(frozenset().union(*groups) for groups in product(*choices))


@dataclass(frozen=True)
class Leaf:
    offset: int
    scalar: Scalar
    path: tuple[PathStep, ...]


@dataclass(frozen=True)
class Layout:
    size: int
    alignment: int
    leaves: tuple[Leaf, ...]

    @property
    def transport(self) -> Classified:
        slots = (self.size + 7) // 8
        if slots > 2 or any(leaf.offset % leaf.scalar.width for leaf in self.leaves):
            return Classified(None, slots)
        classes = []
        for lane in range(slots):
            present = {
                leaf.scalar.kind
                for leaf in self.leaves
                if leaf.offset < (lane + 1) * 8
                and leaf.offset + leaf.scalar.width > lane * 8
            }
            if present:
                classes.append("i" if "i" in present else "s")
        return Classified("".join(classes), slots)


def _align_up(size: int, alignment: int) -> int:
    return (size + alignment - 1) // alignment * alignment


def layout(ty: Type) -> Layout:
    if isinstance(ty, Scalar):
        return Layout(ty.width, ty.width, (Leaf(0, ty, ()),))
    if isinstance(ty, Array):
        if ty.count < 1:
            raise ValueError("an array must contain an element")
        element = layout(ty.element)
        return Layout(
            ty.count * element.size,
            element.alignment,
            tuple(
                Leaf(i * element.size + leaf.offset, leaf.scalar, (i, *leaf.path))
                for i in range(ty.count)
                for leaf in element.leaves
            ),
        )
    if not ty.fields:
        raise ValueError("an aggregate must contain a field")
    if isinstance(ty, Union):
        members = tuple(map(layout, ty.fields))
        alignment = max(member.alignment for member in members)
        return Layout(
            _align_up(max(member.size for member in members), alignment),
            alignment,
            tuple(
                Leaf(leaf.offset, leaf.scalar, (f"f{i}", *leaf.path))
                for i, member in enumerate(members)
                for leaf in member.leaves
            ),
        )
    size, alignment = 0, 1
    leaves: list[Leaf] = []
    for i, field in enumerate(ty.fields):
        member = layout(field)
        effective_alignment = 1 if ty.packed else member.alignment
        size = _align_up(size, effective_alignment)
        leaves.extend(
            Leaf(size + leaf.offset, leaf.scalar, (f"f{i}", *leaf.path))
            for leaf in member.leaves
        )
        size += member.size
        alignment = max(alignment, effective_alignment)
    return Layout(_align_up(size, alignment), alignment, tuple(leaves))


FIXTURES = {
    "integer-dominates-float": Record((Scalar.FLOAT, Scalar.INT)),
    "integer-double": Record(
        (Record((Scalar.BYTE, Scalar.HALF, Scalar.INT)), Scalar.DOUBLE)
    ),
    "double-integer": Record(
        (Scalar.DOUBLE, Record((Scalar.BYTE, Scalar.HALF, Scalar.INT)))
    ),
    "float-array": Record((Array(2, Scalar.FLOAT), Scalar.DOUBLE)),
    "nested-doubles": Record((Record((Scalar.DOUBLE,)), Record((Scalar.DOUBLE,)))),
    "double-array": Record((Array(2, Scalar.DOUBLE),)),
    "integer-array": Record((Array(3, Scalar.INT),)),
    "tail-padding": Record((Scalar.LONG, Record((Scalar.BYTE, Scalar.HALF)))),
    "three-eightbytes": Record((Array(3, Scalar.INT), Scalar.DOUBLE)),
    "four-eightbytes": Record((Array(6, Scalar.INT), Scalar.DOUBLE)),
    "nine-eightbytes": Record((Array(8, Scalar.DOUBLE), Scalar.BYTE)),
    "shifted-integer-integer": Record((Scalar.INT, Record((Scalar.FLOAT, Scalar.INT)))),
    "shifted-integer-sse": Record((Scalar.INT, Record((Scalar.INT, Scalar.FLOAT)))),
}


_BYTE_FLOAT = Record((Scalar.BYTE, Scalar.FLOAT), packed=True)
_BYTE_DOUBLE = Record((Scalar.BYTE, Scalar.DOUBLE), packed=True)
PACKED_FIXTURES = {
    "unaligned-float": _BYTE_FLOAT,
    "unaligned-double": _BYTE_DOUBLE,
    "aligned-float": Record((Array(4, Scalar.BYTE), Scalar.FLOAT), packed=True),
    "aligned-double": Record((Scalar.DOUBLE, Scalar.BYTE), packed=True),
    "unaligned-natural-child": Record(
        (Scalar.BYTE, Record((Scalar.DOUBLE,))), packed=True
    ),
    "restored-float": Record((Array(3, Scalar.BYTE), _BYTE_FLOAT), packed=True),
    "nested-in-natural-parent": Record((Scalar.INT, _BYTE_FLOAT)),
    "restored-double": Record((Array(7, Scalar.BYTE), _BYTE_DOUBLE), packed=True),
}


PACKED_ARRAY_BOUNDARY = Record(
    (Array(3, Scalar.BYTE), Array(2, _BYTE_FLOAT)), packed=True
)

_FLOAT_OR_INT = Union((Scalar.FLOAT, Scalar.INT))
_TWO_DOUBLES = Array(2, Scalar.DOUBLE)
_INT_DOUBLE = Record((Scalar.LONG, Scalar.DOUBLE))
_DOUBLE_INT = Record((Scalar.DOUBLE, Scalar.LONG))
UNION_FIXTURES: dict[str, Aggregate] = {
    "overlay-sse": Union((Scalar.FLOAT, Scalar.DOUBLE)),
    "overlay-integer": Union((Scalar.DOUBLE, Scalar.LONG)),
    "overlay-two-sse": Union(
        (Record((Scalar.DOUBLE, Scalar.DOUBLE)), Array(3, Scalar.FLOAT))
    ),
    "overlay-integer-sse": Union((_INT_DOUBLE, _TWO_DOUBLES)),
    "overlay-sse-integer": Union((_DOUBLE_INT, _TWO_DOUBLES)),
    "overlay-two-integers": Union((_INT_DOUBLE, _DOUBLE_INT)),
    "array-of-union": Record((Array(2, _FLOAT_OR_INT),)),
    "shifted-union": Record(
        (
            Scalar.INT,
            Union(
                (Record((Scalar.FLOAT, Scalar.INT)), Record((Scalar.INT, Scalar.FLOAT)))
            ),
        )
    ),
    "overlay-rounded": Union((Array(3, Scalar.INT), Scalar.DOUBLE)),
    "nested-union": Union((_FLOAT_OR_INT, Scalar.DOUBLE)),
    "overlay-memory": Union((Array(3, Scalar.DOUBLE), Scalar.BYTE)),
    "overlay-large-memory": Union((Array(4, Scalar.DOUBLE), Scalar.BYTE)),
}


def certified_fixtures(
    path: Path = EXPORT, fixtures: Mapping[str, Aggregate] = FIXTURES
) -> dict[str, Layout]:
    layouts = {name: layout(ty) for name, ty in fixtures.items()}
    expected = []
    for name, value in layouts.items():
        transport = value.transport
        label = transport.payload if transport.payload is not None else "memory"
        expected.append(
            [
                name,
                str(value.size),
                str(value.alignment),
                label,
                str(transport.stack_slots),
            ]
        )
    with path.open(newline="", encoding="utf-8") as stream:
        if list(csv.reader(stream)) != expected:
            raise ValueError(f"{path}: recursive layout or transport differs from Lean")
    return layouts


RETURN_FIXTURES = {
    **FIXTURES,
    **PACKED_FIXTURES,
    "single-float": Record((Scalar.FLOAT,)),
}


def result_registers(result: Classified) -> tuple[str, ...] | None:
    if result.payload is None:
        return None
    positions, _ = allocate((result,))
    return tuple(
        {"g0": "rax", "g1": "rdx", "x0": "xmm0", "x1": "xmm1"}[pos]
        for pos in positions[0]
    )


def result_arguments(result: Classified) -> tuple[str, ...]:
    initial = State(gp=int(result.payload is None))
    positions, _ = allocate((Arg.INT,) * 6 + (Arg.FP,), initial=initial)
    return tuple(placement for (placement,) in positions)


def certified_returns(
    path: Path = RETURN_EXPORT, fixtures: Mapping[str, Aggregate] = RETURN_FIXTURES
) -> dict[str, Layout]:
    layouts = {name: layout(ty) for name, ty in fixtures.items()}
    expected = []
    for name, value in layouts.items():
        used = result_registers(value.transport)
        expected.append(
            [
                name,
                "rdi->rax" if used is None else "+".join(used),
                "+".join(result_arguments(value.transport)),
            ]
        )
    with path.open(newline="", encoding="utf-8") as stream:
        if list(csv.reader(stream)) != expected:
            raise ValueError(
                f"{path}: return or named argument placement differs from Lean"
            )
    return layouts
