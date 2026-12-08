# SPDX-License-Identifier: Apache-2.0
"""Resolve loads from non-escaping OpenCL SPIR-V function-local storage."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

_TYPE_VECTOR, _TYPE_ARRAY, _TYPE_STRUCT, _TYPE_POINTER = 23, 28, 30, 32
_VARIABLE, _LOAD, _STORE = 59, 61, 62
_ACCESS, _IN_BOUNDS_ACCESS, _PTR_ACCESS, _IN_BOUNDS_PTR_ACCESS = 65, 66, 67, 70
_DECORATE, _MEMBER_DECORATE = 71, 72
_ARRAY_STRIDE, _OFFSET = 6, 35
_COPY, _TO_GENERIC, _FROM_GENERIC, _BITCAST = 83, 121, 122, 124
_LABEL, _LIFETIME_START, _LIFETIME_STOP = 248, 256, 257
_FUNCTION, _GENERIC = 7, 8
_ALIGNED = 2

LOCAL_MEMORY_TYPE_OPS = {
    _TYPE_VECTOR,
    _TYPE_ARRAY,
    _TYPE_STRUCT,
    _TYPE_POINTER,
    _MEMBER_DECORATE,
}

_ACCESS_CHAINS = {_ACCESS, _IN_BOUNDS_ACCESS, _PTR_ACCESS, _IN_BOUNDS_PTR_ACCESS}
_POINTER_ARITHMETIC = {_PTR_ACCESS, _IN_BOUNDS_PTR_ACCESS}
_POINTER_ALIASES = _ACCESS_CHAINS | {_COPY, _TO_GENERIC, _FROM_GENERIC, _BITCAST}


@dataclass
class LocalMemoryTypes:
    pointers: dict[int, tuple[int, int]] = field(default_factory=dict)
    structures: dict[int, tuple[int, ...]] = field(default_factory=dict)
    arrays: dict[int, int] = field(default_factory=dict)
    explicit_layouts: set[int] = field(default_factory=set)

    def observe(self, op: int, args: tuple[int, ...]) -> None:
        if op == _TYPE_POINTER and len(args) == 3:
            self.pointers[args[0]] = (args[1], args[2])
        elif op == _TYPE_STRUCT and args:
            self.structures[args[0]] = args[1:]
        elif op in (_TYPE_ARRAY, _TYPE_VECTOR) and len(args) == 3:
            self.arrays[args[0]] = args[1]
        elif op == _DECORATE and len(args) == 3 and args[1] == _ARRAY_STRIDE:
            self.explicit_layouts.add(args[0])
        elif op == _MEMBER_DECORATE and len(args) == 4 and args[2] == _OFFSET:
            self.explicit_layouts.add(args[0])

    def child(self, type_id: int, index: int) -> int | None:
        if type_id in self.explicit_layouts:
            return None
        if type_id in self.structures:
            members = self.structures[type_id]
            return members[index] if index < len(members) else None
        # The stored specialization composite supplies the actual index bound.
        return self.arrays.get(type_id)


@dataclass
class _Slot:
    stores: dict[int, int] = field(default_factory=dict)
    reads: set[tuple[int, ...]] = field(default_factory=set)
    unproven_order: bool = False
    uncertain: bool = False
    ended: bool = False


@dataclass(frozen=True)
class _Pointer:
    slot: _Slot
    pointee: int
    path: tuple[int, ...] | None


def _ordinary_access(operands: tuple[int, ...]) -> bool:
    return not operands or (len(operands) == 2 and operands[0] == _ALIGNED)


@dataclass
class LocalSpecializationMemory:
    """Keep full-value evidence when aliasing or store order is ambiguous."""

    types: LocalMemoryTypes
    integers: dict[int, int]
    composites: dict[int, int]
    budget: int
    aliases: dict[int, _Pointer] = field(default_factory=dict)
    stores: list[_Slot] = field(default_factory=list)
    labels: int = 0

    def observe(self, op: int, args: tuple[int, ...]) -> int | None:
        """Return the ID of a store whose use must be decided at function end."""
        if op == _LABEL:
            self.labels += 1
            return None
        if op == _VARIABLE and len(args) == 3 and args[2] == _FUNCTION:
            definition = self.types.pointers.get(args[0])
            if definition and definition[0] == _FUNCTION:
                self.aliases[args[1]] = _Pointer(_Slot(), definition[1], ())
            return None
        if not self.aliases:
            return None
        if op in _POINTER_ALIASES and len(args) >= 3:
            if source := self.aliases.get(args[2]):
                self._alias(op, args, source)
                return None
        elif op == _STORE and len(args) >= 2:
            return self._observe_store(args)
        elif op == _LOAD and len(args) >= 3:
            if source := self.aliases.get(args[2]):
                self._load(source, args[0], args[3:])
            return None
        elif op in (_LIFETIME_START, _LIFETIME_STOP) and len(args) == 2:
            self._observe_lifetime(op, args[0])
            return None
        for pointer_id in self.aliases.keys() & args:
            self.aliases[pointer_id].slot.uncertain = True
        return None

    def _observe_store(self, args: tuple[int, ...]) -> int | None:
        target, value = args[:2]
        if escaped := self.aliases.get(value):
            escaped.slot.uncertain = True
        if destination := self.aliases.get(target):
            return self._store(destination, value, args[2:])
        return None

    def _observe_lifetime(self, op: int, pointer_id: int) -> None:
        if pointer := self.aliases.get(pointer_id):
            if op == _LIFETIME_STOP:
                pointer.slot.ended = True
            elif pointer.slot.stores:
                pointer.slot.uncertain = True

    def selected(self) -> Iterable[tuple[int, set[tuple[int, ...]] | None]]:
        for slot in self.stores:
            values = set(slot.stores.values())
            paths = None
            # A read can observe any whole-object write from another block.
            # Project onto every candidate instead of guessing its predecessor.
            if (
                slot.reads
                and not slot.uncertain
                and (len(slot.stores) > 1 or not slot.unproven_order)
            ):
                if len(values) > 1:
                    self.budget -= len(values) * len(slot.reads)
                if self.budget >= 0:
                    paths = slot.reads
            for value in values:
                yield value, paths

    def _store(
        self, pointer: _Pointer, value: int, operands: tuple[int, ...]
    ) -> int | None:
        slot = pointer.slot
        if (
            self.labels not in slot.stores
            and self.labels > 0
            and not slot.ended
            and not slot.uncertain
            and pointer.path == ()
            and self.composites.get(value) == pointer.pointee
            and _ordinary_access(operands)
        ):
            if not slot.stores:
                self.stores.append(slot)
            slot.stores[self.labels] = value
            return value
        slot.uncertain = True
        return None

    def _load(
        self, pointer: _Pointer, result_type: int, operands: tuple[int, ...]
    ) -> None:
        slot = pointer.slot
        if (
            not slot.stores
            or slot.ended
            or pointer.path is None
            or pointer.pointee != result_type
            or not _ordinary_access(operands)
        ):
            slot.uncertain = True
        else:
            # One store in a different, non-entry block may not dominate
            # this read. Leave single-store cases conservative.
            if 1 not in slot.stores and self.labels not in slot.stores:
                slot.unproven_order = True
            slot.reads.add(pointer.path)

    def _alias(self, op: int, args: tuple[int, ...], source: _Pointer) -> None:
        result = self.types.pointers.get(args[0])
        if result is None or result[0] not in (_FUNCTION, _GENERIC):
            source.slot.uncertain = True
            return
        pointee = result[1]
        if op in _ACCESS_CHAINS:
            path = self._access_path(op, args[3:], source, pointee)
        elif op == _BITCAST and len(args) == 3:
            path = self._first_member_path(source, pointee)
        else:
            path = source.path if len(args) == 3 and source.pointee == pointee else None
        self.aliases[args[1]] = _Pointer(source.slot, pointee, path)

    def _access_path(
        self, op: int, index_ids: tuple[int, ...], source: _Pointer, pointee: int
    ) -> tuple[int, ...] | None:
        if source.path is None:
            return None
        if op in _POINTER_ARITHMETIC:
            # Only zero keeps the base pointer in the same object.
            if not index_ids or self.integers.get(index_ids[0]) != 0:
                return None
            index_ids = index_ids[1:]
        self.budget -= len(source.path) + len(index_ids)
        if self.budget < 0:
            return None
        current = source.pointee
        indices = []
        for index_id in index_ids:
            index = self.integers.get(index_id)
            if index is None or (child := self.types.child(current, index)) is None:
                return None
            current = child
            indices.append(index)
        return source.path + tuple(indices) if current == pointee else None

    def _first_member_path(
        self, source: _Pointer, pointee: int
    ) -> tuple[int, ...] | None:
        if source.path is None or source.pointee == pointee:
            return source.path
        # In the OpenCL layout, the first member has offset zero unless an
        # explicit Offset says otherwise. Other pointer reinterpretations
        # may overlap a member without preserving its type or extent.
        self.budget -= len(source.path)
        current = source.pointee
        depth = 0
        while self.budget > 0:
            child = self.types.child(current, 0)
            if child is None:
                break
            self.budget -= 1
            depth += 1
            if child == pointee:
                return source.path + (0,) * depth
            current = child
        return None
