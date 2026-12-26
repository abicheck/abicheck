# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""The x86_64 SysV return convention of a by-value record, from its header layout.

A function that returns a record by value returns it in registers or through a
hidden caller-provided pointer (sret), by the System V x86_64 classification
(psABI, section 3.2.3): a record larger than 16 bytes, or with an unaligned
field, is MEMORY; a record of at most 16 bytes is classified eightbyte by
eightbyte as INTEGER (returned in RAX, then RDX) or SSE (XMM0, then XMM1), an
INTEGER eightbyte winning over an SSE one that shares it.

The classification reads only what the header records: each member's spelling
and its ``offset_bits``, and the record's size from the semantic IR. A member
this table does not decide (an unresolved record or array, a vector wider than
16 bytes) makes the convention unknown, and an unknown side yields no finding.
The check runs only on LP64 x86_64 ELF snapshots, which is the model the table
is written for.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from math import prod
from typing import Protocol

from ..diff_helpers import make_change
from ..model.abi_fundamental import AbiFundamental, Indirection
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.entities import RecordType, TypeField
from ..model.fact import Fact
from ..model.lp64_scalars import lp64_scalar
from ..model.semantic_ir import CanonicalEntity
from ..model.semantic_ir_record_layout import entity_layout
from ..model.snapshot import AbiSnapshot

__all__ = [
    "record_return_convention_changes",
    "returned_by_value_records",
    "return_convention",
    "scalar_leaves",
    "attribute_return_exports",
    "ARRAY_ELEMENT",
    "Piece",
    "member_pieces",
]


class LayoutIndex(Protocol):
    """The ``RecordLayoutIndex`` surface this module reads."""

    @property
    def lp64_x86_64(self) -> bool: ...

    @property
    def pointer_bits(self) -> int: ...

    @property
    def returned_by_value(self) -> frozenset[str]: ...

    @property
    def records_by_name(self) -> dict[str, RecordType]: ...

    def entity_for(self, _record: RecordType) -> CanonicalEntity | None: ...


@dataclass(frozen=True)
class Piece:
    """One scalar as the calling conventions see it, in bits."""

    offset: int
    size: int
    #: ``INTEGER``, ``POINTER``, ``FLOAT``, ``VECTOR`` or ``X87``.
    kind: str
    align: int
    #: ``own`` for a scalar member of the passed structure itself, ``array`` for
    #: an element of an array, else ``nested``.
    held: str = "nested"


_POINTER_CV = frozenset({"const", "volatile", "restrict", "__restrict"})


def _is_pointer(spelling: str) -> bool:
    """Whether *spelling* is a pointer or reference, not one to a member."""
    if "[" in spelling:
        return False
    if "(*)" in spelling:
        return True
    words = spelling.replace("*", " * ").replace("&", " & ").split()
    while words and words[-1] in _POINTER_CV:
        words.pop()
    return len(words) > 1 and words[-1] in ("*", "&") and words[-2][-1] != ":"


#: How GCC and Clang name the complex types in debug info.
_COMPLEX = {
    f"{word} {part}": bits
    for word in ("_Complex", "complex")
    for part, bits in (("float", 32), ("double", 64))
}


def member_pieces(member: TypeField, pointer_bits: int = 64) -> list[Piece] | None:
    """*member*'s scalars, or ``None`` when its type does not decide them.

    Read from the ABI fact (``TypeField.type_abi_fact``): a fundamental, an
    enumeration, a pointer or a short vector. Debug info gives a pointer no fact;
    its spelling says it. A vector wider than 16 bytes travels by the CPU
    features the caller was built for, and stays undecided.
    """
    at = member.offset_bits
    if at is None:
        return None
    fact = member.type_abi_fact
    abi = fact.value if fact is not None and fact.is_present else None
    if member.is_bitfield:
        bits = member.bitfield_bits
        if abi is None or not bits or abi.encoding.is_float or abi.lanes:
            return None
        return [Piece(at, bits, "INTEGER", 1)]
    if abi is None:
        parts = _COMPLEX.get(member.type)
        if parts:
            return [Piece(at + n, parts, "FLOAT", parts) for n in (0, parts)]
        if not _is_pointer(member.type):
            return None
        return [Piece(at, pointer_bits, "POINTER", pointer_bits)]
    size = abi.size * 8
    if abi.indirection is not Indirection.NONE:
        return [Piece(at, size, "POINTER", size)]
    if abi.lanes:
        return [Piece(at, size, "VECTOR", size)] if _short_vector(abi) else None
    if abi.encoding.is_complex:
        half = size // 2
        kind = _float_kind(half, member.type)
        if kind is None:
            return None
        return [Piece(at + part, half, kind, half) for part in (0, half)]
    if abi.encoding.is_float:
        kind = _float_kind(size, member.type)
        return None if kind is None else [Piece(at, size, kind, size)]
    return [Piece(at, size, "INTEGER", size)]


def _short_vector(abi: AbiFundamental) -> bool:
    # Clang passes a one-lane integer vector in a general register, GCC does not.
    return abi.size in (8, 16) and abi.lanes > 1


def _float_kind(bits: int, spelling: str) -> str | None:
    """``X87`` stands for ``long double``, whatever format the target gives it."""
    if bits <= 64:
        return "FLOAT"
    if "long double" in spelling:
        return "X87"
    return "FLOAT" if "128" in spelling else None


def _classes(piece: Piece) -> tuple[str, str]:
    """The psABI class of the first and of each further eightbyte of *piece*."""
    if piece.kind in ("INTEGER", "POINTER"):
        return "INTEGER", "INTEGER"
    if piece.kind == "X87":
        return "X87", "X87UP"
    return "SSE", "SSEUP"


def _merge(current: str | None, new: str) -> str:
    """The class of an eightbyte two scalars share (psABI 3.2.3 step 4)."""
    if current is None or current == new:
        return new
    if "INTEGER" in (current, new):
        return "INTEGER"
    if "X87" in current + new or "MEMORY" in (current, new):
        return "MEMORY"
    return "SSE"


def return_convention(
    size_bits: int | None, fields: list[TypeField], pointer_bits: int = 64
) -> tuple[str, ...] | None:
    """``("memory",)``, ``("x87",)`` or ``("regs", eightbyte classes)``, or
    ``None`` if undecided."""
    if size_bits is None or size_bits % 8:
        return None
    size = size_bits // 8
    if size == 0:
        return None
    if size > 16:
        return ("memory",)
    eightbytes: list[str | None] = [None] * ((size + 7) // 8)
    for member in fields:
        pieces = member_pieces(member, pointer_bits)
        if pieces is None:
            return None
        for piece in pieces:
            if piece.offset % piece.align:
                return ("memory",)
            first, last = piece.offset // 64, (piece.offset + piece.size - 1) // 64
            if last >= len(eightbytes):
                return None
            head, rest = _classes(piece)
            for index in range(first, last + 1):
                eightbytes[index] = _merge(
                    eightbytes[index], head if index == first else rest
                )
    return _cleaned(eightbytes)


def _cleaned(eightbytes: list[str | None]) -> tuple[str, ...] | None:
    """The convention of merged *eightbytes* (psABI 3.2.3 step 5)."""
    if None in eightbytes:
        # A padding-only eightbyte has no class of its own; not decided here.
        return None
    classes = [str(c) for c in eightbytes]
    if classes == ["X87", "X87UP"]:
        return ("x87",)
    if not {"MEMORY", "X87", "X87UP"}.isdisjoint(classes):
        return ("memory",)
    if classes[0] != "SSE":
        classes = ["SSE" if c == "SSEUP" else c for c in classes]
    return ("regs", *classes)


#: The most elements an aggregate passed in registers can hold.
_MAX_ELEMENTS = 64
#: The name a leaf that is part of an array carries.
ARRAY_ELEMENT = "[]"


def _array_elements(member: TypeField, index: LayoutIndex) -> list[TypeField] | None:
    """The scalar leaves of an array member, or ``None`` when undecided."""
    element, _, bounds = member.type.strip().partition("[")
    extents = bounds[:-1].split("][")
    plain = all(c.isalnum() or c in "_ :" for c in element)
    if not plain or not all(n.isdecimal() for n in extents):
        return None
    if member.is_bitfield or member.offset_bits is None:
        return None
    count = prod(int(n) for n in extents)
    if not 0 < count <= _MAX_ELEMENTS:
        return None
    ids = member.type_identities_fact
    named = ids.value if ids is not None and ids.is_present else None
    if named:
        record = index.records_by_name.get(named[0]) if len(named) == 1 else None
        if record is None or not record.size_bits:
            return None
        one = _scalar_fields(record, index, 0, set())
        size = record.size_bits
    else:
        abi = lp64_scalar(element, index.pointer_bits // 8)
        if abi is None:
            return None
        one = [TypeField(member.name, element.strip(), 0)]
        one[0].type_abi_fact = Fact.present(abi)
        size = abi.size * 8
    if one is None:
        return None
    return [
        replace(
            leaf,
            name=ARRAY_ELEMENT,
            offset_bits=member.offset_bits + i * size + (leaf.offset_bits or 0),
        )
        for i in range(count)
        for leaf in one
    ]


def _unnamed_elements(
    record: RecordType, member: TypeField, index: LayoutIndex
) -> list[TypeField] | None:
    """The scalars of a member whose own type has no name.

    Its members are recorded without offsets, so only a union's and a lone one's
    are known: they start where *member* does.
    """
    unnamed = (record.embedded_aggregates or {}).get(member.name)
    if unnamed is None or member.offset_bits is None:
        return None
    if unnamed.kind != "union" and len(unnamed.members) != 1:
        return None
    leaves = []
    for name, spelling, bits in unnamed.members:
        leaf = TypeField(name, spelling, member.offset_bits)
        abi = lp64_scalar(spelling, index.pointer_bits // 8)
        if abi is not None:
            leaf.type_abi_fact = Fact.present(abi)
        if bits is not None or member_pieces(leaf) is None:
            return None
        leaves.append(leaf)
    return leaves


def _scalar_fields(
    record: RecordType, index: LayoutIndex, offset: int, active: set[int]
) -> list[TypeField] | None:
    """Expand nonvirtual base and record subobjects at their observed bit offsets."""
    if (
        id(record) in active
        or record.resolved_virtual_bases()
        or record.resolved_vtable()
    ):
        return None
    active = active | {id(record)}
    leaves = []
    for base in record.resolved_bases():
        scope = (record.qualified_name or "").rpartition("::")[0]
        target = index.records_by_name.get(f"{scope}::{base}") if scope else None
        if target is None:
            target = index.records_by_name.get(base)
        base_offset = record.base_offsets.get(base)
        if target is None or base_offset is None:
            return None
        nested = _scalar_fields(target, index, offset + base_offset, active)
        if nested is None:
            return None
        leaves.extend(nested)
    for member in record.fields:
        if member.offset_bits is None:
            return None
        if member_pieces(member) is not None:
            leaves.append(
                replace(member, offset_bits=offset + member.offset_bits)
                if offset
                else member
            )
            continue
        elements = _array_elements(member, index)
        if elements is None:
            elements = _unnamed_elements(record, member, index)
        if elements is not None:
            leaves.extend(
                replace(leaf, offset_bits=offset + (leaf.offset_bits or 0))
                for leaf in elements
            )
            continue
        ids = member.type_identities_fact
        if (
            member.is_bitfield
            or any(c in member.type for c in "[]*&")
            or ids is None
            or not ids.is_present
            or len(ids.value or ()) != 1
        ):
            return None
        target = index.records_by_name.get((ids.value or ())[0])
        if target is None:
            return None
        nested = _scalar_fields(target, index, offset + member.offset_bits, active)
        if nested is None:
            return None
        leaves.extend(nested)
    return leaves


def scalar_leaves(record: RecordType, index: LayoutIndex) -> list[TypeField] | None:
    """*record*'s scalars at their offsets, or ``None`` when one is undecided."""
    return _scalar_fields(record, index, 0, set())


def _record_convention(
    size: int | None, record: RecordType, index: LayoutIndex
) -> tuple[str, ...] | None:
    if size is None or size > 128:
        return return_convention(size, record.fields)
    fields = _scalar_fields(record, index, 0, set())
    return return_convention(size, fields) if fields is not None else None


def returned_by_value_records(functions: Iterable[Function]) -> frozenset[str]:
    """The record identities some declared function returns by value.

    Read from ``Function.return_by_value_fact`` (set by the header backend from
    the declared type graph) and the resolved identities of the return type.
    A function whose fact is unset or False contributes nothing, and a return
    type whose identities are unresolved contributes nothing -- an undetermined
    return never yields a finding.
    """
    names: set[str] = set()
    for function in functions:
        by_value = function.return_by_value_fact
        if by_value is None or by_value.value is not True:
            continue
        identities = function.return_type_identities_fact
        if identities is None or not identities.is_present:
            continue
        names.update(identities.value or ())
    return frozenset(names)


def record_return_convention_changes(
    changes: list[Change],
    name: str,
    t_old: RecordType,
    t_new: RecordType,
    old_index: LayoutIndex,
    new_index: LayoutIndex,
) -> None:
    """Append ``STRUCT_RETURN_CONVENTION_CHANGED`` for one matched record pair.

    Only when both sides are LP64 x86_64 ELF, the record is returned by value
    by some declared function, and both sides' conventions are decided and
    differ. An undecided side yields no finding.
    """
    if not (old_index.lp64_x86_64 and new_index.lp64_x86_64):
        return
    keys = {name, t_old.qualified_name, t_new.qualified_name} - {None}
    if not keys & (old_index.returned_by_value | new_index.returned_by_value):
        return
    old_size, _ = entity_layout(old_index.entity_for(t_old))
    new_size, _ = entity_layout(new_index.entity_for(t_new))
    old_conv = _record_convention(
        old_size.value if old_size.is_present else None, t_old, old_index
    )
    new_conv = _record_convention(
        new_size.value if new_size.is_present else None, t_new, new_index
    )
    # A nontrivial copy or destructor forces an invisible result pointer,
    # even for a one-word record. Older snapshots lack this independent fact;
    # do not infer a transition from a one-sided observation.
    if t_old.trivial_for_calls is not None and t_new.trivial_for_calls is not None:
        if not t_old.trivial_for_calls:
            old_conv = ("memory",)
        if not t_new.trivial_for_calls:
            new_conv = ("memory",)
    if old_conv is None or new_conv is None or old_conv == new_conv:
        return
    qualified = t_new.qualified_name or t_old.qualified_name
    changes.append(
        make_change(
            ChangeKind.STRUCT_RETURN_CONVENTION_CHANGED,
            symbol=name,
            name=name,
            old=_describe(old_conv),
            new=_describe(new_conv),
            description=(
                f"{name}: by-value return convention changed "
                f"({_describe(old_conv)} -> {_describe(new_conv)})"
            ),
            qualified_name=qualified,
            entity_id=t_old.entity_id or t_new.entity_id,
        )
    )


def _describe(conv: tuple[str, ...]) -> str:
    if conv[0] == "memory":
        return "memory (sret)"
    if conv[0] == "x87":
        return "x87 register"
    return "regs(" + ",".join(conv[1:]) + ")"


def attribute_return_exports(changes: list[Change], old: AbiSnapshot) -> None:
    """Attribute returning exports by resolved identity in the frozen client ABI."""
    returns = [
        c for c in changes if c.kind is ChangeKind.STRUCT_RETURN_CONVENTION_CHANGED
    ]
    if returns:
        from .export_names import default_export_names

        exports = default_export_names(old) or set()
        by_record: dict[str, set[str]] = {}
        for fn in old.declarations.functions:
            by_value = fn.return_by_value_fact
            identities = fn.return_type_identities_fact
            if (
                fn.mangled in exports
                and by_value is not None
                and by_value.value is True
                and identities is not None
                and identities.is_present
            ):
                for identity in identities.value or ():
                    by_record.setdefault(identity, set()).add(fn.mangled)
        for change in returns:
            change.affected_symbols = sorted(
                by_record.get(change.qualified_name or change.symbol, ())
            )
