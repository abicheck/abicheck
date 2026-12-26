# SPDX-License-Identifier: Apache-2.0
"""Drop the type change of a slot that is only written in another way.

No Itanium name encodes a result, a field, a base class, a variable or an
alias, and castxml has no name at all for a constructor. Detectors therefore
compare the written text, and ``buffer<float, 1>`` rewritten as ``buffer<float>``
looks like another type. The ``canonical-type`` rows of
``model/source_name_table`` hold what the compiler reads there.

A change is dropped only when *both* snapshots have that row and the rows are
equal. Equal rows mean the same C++ type under the same qualified name, so no
caller can see a difference in the slot. What the type itself contains is
compared where it is declared, and it keeps its own findings. Without a row on
either side every change keeps what its detector said.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from ..model.canonical_type_spelling import (
    adjusted_parameter,
    builtin_canonical_spelling,
)
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.identity import Namespace, Record
from ..model.snapshot import AbiSnapshot
from ..model.source_name_table import CANONICAL_TYPE
from ..model.synthetic_key import synthetic_ctor_owner
from .parameter_facts import swapped_positions

__all__ = ["drop_same_type_respellings"]

_Table = Mapping[str, str]

#: The row family that answers each kind about a function or variable symbol.
_SYMBOL_SLOTS = {
    ChangeKind.FUNC_RETURN_CHANGED: "result",
    ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED: "result",
    ChangeKind.RETURN_POINTER_LEVEL_CHANGED: "result",
    ChangeKind.VAR_TYPE_CHANGED: "variable",
    ChangeKind.FUNC_PARAMS_CHANGED: "parameters",
    ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED: "parameters",
    ChangeKind.TEMPLATE_PARAM_TYPE_CHANGED: "parameters",
    ChangeKind.PARAM_POINTER_LEVEL_CHANGED: "parameters",
}
#: The kinds that a declaration in a named scope is the subject of.
_NAMED_SLOTS = {
    ChangeKind.TYPE_FIELD_TYPE_CHANGED: "field",
    ChangeKind.UNION_FIELD_TYPE_CHANGED: "field",
    ChangeKind.TYPE_BASE_CHANGED: "bases",
    ChangeKind.TYPEDEF_BASE_CHANGED: "typedef",
}
#: A constructor keyed by its spelled parameters appears as both of these.
_CONSTRUCTORS = frozenset({ChangeKind.FUNC_REMOVED, ChangeKind.FUNC_ADDED})
_KINDS = (
    _SYMBOL_SLOTS.keys()
    | _NAMED_SLOTS.keys()
    | _CONSTRUCTORS
    | {ChangeKind.OVERLOAD_SET_REROUTED}
)


def _names(change: Change) -> list[str]:
    """The qualified names that the subject's row can be recorded under."""
    names = [change.qualified_name] if change.qualified_name else []
    if (entity := change.entity_id) is not None and entity.leaf_name:
        scope = [
            part.name
            for part in entity.scope
            if isinstance(part, (Namespace, Record)) and part.name
        ]
        if len(scope) == len(entity.scope):
            names.append("::".join((*scope, entity.leaf_name)))
    return names


def _keyword_type(
    snapshot: AbiSnapshot, change: Change, value: str | None
) -> str | None:
    """The type of a slot written with keywords alone. It has no row, because
    the text that the detector compared is then the type itself."""
    family = _SYMBOL_SLOTS.get(change.kind)
    if family in ("result", "parameters"):
        function = snapshot.function_map.get(change.symbol)
        if function is None:
            return None
        if family == "parameters":
            types = [builtin_canonical_spelling(p.type) for p in function.params]
            known = [adjusted_parameter(t) for t in types if t is not None]
            return json.dumps(known) if len(known) == len(types) else None
        value = function.return_type
    return builtin_canonical_spelling(value) if value else None


def _sides(
    change: Change, old: AbiSnapshot, new: AbiSnapshot
) -> tuple[Function | None, Function | None]:
    """The function of *change* on both sides. A constructor without a symbol is
    keyed by its written parameters, so its other side can have another key: it
    is the only constructor of the class that the first side does not have."""
    maps = old.function_map, new.function_map
    before, after = (functions.get(change.symbol) for functions in maps)
    owner = synthetic_ctor_owner(change.symbol)
    if owner is None or (before is None) == (after is None):
        return before, after
    here, there = maps if after is None else maps[::-1]
    others = [
        function
        for key, function in there.items()
        if key not in here and synthetic_ctor_owner(key) == owner
    ]
    other = others[0] if len(others) == 1 else None
    return (before, other) if after is None else (other, after)


def _reordered(change: Change, old: AbiSnapshot, new: AbiSnapshot) -> bool:
    """Whether parameters of one type traded places. Every slot then keeps its
    type, and the change is still real: a caller's values reach other parameters."""
    before, after = _sides(change, old, new)
    if before is None or after is None:
        return False
    return bool(
        swapped_positions(
            [p.type for p in before.params],
            [p.name for p in before.params],
            [p.type for p in after.params],
            [p.name for p in after.params],
        )
    )


def _size_changed(
    change: Change, family: str, old: AbiSnapshot, new: AbiSnapshot
) -> bool:
    """Whether the compiler's own size or encoding of the slot differs. Equal rows
    cannot answer that: the snapshots then contradict themselves."""
    if family == "variable":
        facts = [
            [s.variable_map[change.symbol].type_abi_fact]
            for s in (old, new)
            if change.symbol in s.variable_map
        ]
    else:
        functions = _sides(change, old, new)
        facts = [
            [f.return_type_abi_fact]
            if family == "result"
            else [p.type_abi_fact for p in f.params]
            for f in functions
            if f is not None
        ]
    return len(facts) == 2 and any(
        a is not None
        and b is not None
        and a.is_present
        and b.is_present
        and a.value != b.value
        for a, b in zip(*facts, strict=False)
    )


def _same_slot(change: Change, old: AbiSnapshot, new: AbiSnapshot) -> bool:
    if (family := _SYMBOL_SLOTS.get(change.kind)) is not None:
        if family == "parameters" and _reordered(change, old, new):
            return False
        if _size_changed(change, family, old, new):
            return False
        slots = [f"{family} {change.symbol}"]
    else:
        family = _NAMED_SLOTS[change.kind]
        member = f"::{change.field_name}" if family == "field" else ""
        slots = [f"{family} {name}{member}" for name in _names(change)]
    before, after = old.cxx_source_names or {}, new.cxx_source_names or {}
    for slot in slots:
        rows = before.get(CANONICAL_TYPE + slot), after.get(CANONICAL_TYPE + slot)
        if any(rows):
            first = rows[0] or _keyword_type(old, change, change.old_value)
            second = rows[1] or _keyword_type(new, change, change.new_value)
            return first is not None and first == second
    return False


def _constructors(table: _Table, owner: str) -> set[str] | None:
    row = table.get(f"{CANONICAL_TYPE}constructors {owner}")
    return None if row is None else set(map(json.dumps, json.loads(row)))


class _ConstructorSets:
    """The constructors of each class that only one side declares."""

    def __init__(self, old: _Table, new: _Table) -> None:
        self._tables = old, new
        self._answers: dict[str, tuple[bool, bool] | None] = {}

    def differing(self, owner: str) -> tuple[bool, bool] | None:
        """Whether *owner* lost and gained one; ``None`` when not known."""
        if owner not in self._answers:
            self._answers[owner] = self._compared(owner)
        return self._answers[owner]

    def _compared(self, owner: str) -> tuple[bool, bool] | None:
        old, new = (_constructors(table, owner) for table in self._tables)
        if old is None or new is None:
            return None
        return bool(old - new), bool(new - old)


def _constructor_respelled(
    change: Change, sets: _ConstructorSets, old: AbiSnapshot, new: AbiSnapshot
) -> bool:
    if change.kind is ChangeKind.OVERLOAD_SET_REROUTED:
        owner, _, leaf = change.symbol.rpartition("::")
        if not owner or leaf != owner.rpartition("::")[2].partition("<")[0]:
            return False
        # Only a set that both lost and gained an overload is rerouted.
        differing = sets.differing(owner)
        return differing is not None and not all(differing)
    owner_name = synthetic_ctor_owner(change.symbol)
    if owner_name is None:
        return False
    differing = sets.differing(owner_name)
    if differing is None or _reordered(change, old, new):
        return False
    if change.kind is ChangeKind.FUNC_PARAMS_CHANGED:
        return (
            not any(differing)
            and None not in _sides(change, old, new)
            and not _size_changed(change, "parameters", old, new)
        )
    # One spelling cannot be matched to one row, so every constructor of the
    # class on this side of the change must have its equal on the other side.
    return not differing[change.kind is ChangeKind.FUNC_ADDED]


def drop_same_type_respellings(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without those that only respell the type of a slot."""
    if not any(change.kind in _KINDS for change in changes):
        return changes
    before, after = old.cxx_source_names, new.cxx_source_names
    if not before or not after:
        return changes
    sets = _ConstructorSets(before, after)
    kept = []
    for change in changes:
        if change.kind in _SYMBOL_SLOTS or change.kind in _NAMED_SLOTS:
            if _same_slot(change, old, new):
                continue
            if change.kind is ChangeKind.FUNC_PARAMS_CHANGED and (
                _constructor_respelled(change, sets, old, new)
            ):
                continue
        elif change.kind in _KINDS and _constructor_respelled(change, sets, old, new):
            continue
        kept.append(change)
    return kept
