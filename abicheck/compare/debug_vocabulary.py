# SPDX-License-Identifier: Apache-2.0
"""Compare two debug-info views in the vocabulary both of them have.

DWARF before 5 has no ``_Atomic``, before 4 no rvalue reference, and GCC's
strict DWARF 2 no namespace: the producer writes ``int``, ``T &`` and an
unqualified ``T`` in their place. When only one side was built that way, the
difference is one of notation, not of the library. The richer side is then
read in the poorer side's words, so every detector sees like against like, and
a real edit that both sides can express is still found.
"""

from __future__ import annotations

import copy
import dataclasses
from collections import Counter
from collections.abc import Callable
from enum import Enum
from typing import Any

from ..model import AbiSnapshot, ParamKind
from ..model.atomic_spelling import without_atomics
from ..model.debug_vocabulary import (
    ATOMIC,
    NAMESPACE,
    RVALUE_REFERENCE,
    vocabulary_gaps,
    without_scopes,
)
from ..model.identity import EntityId
from .undefined_records import (
    with_undecided_alignments,
    with_undescribed_unions,
    without_one_sided_definitions,
)

__all__ = ["in_shared_vocabulary"]

_SYMBOLS = frozenset({"mangled", "symbol", "linkage_name", "source_location"})
_NAMES = _SYMBOLS | {"name", "qualified_name"}


def in_shared_vocabulary(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> tuple[AbiSnapshot | None, AbiSnapshot]:
    """*old* and *new*, each without the words only it has, nor the records only
    it defines while the other declares them."""
    if old is None:
        return old, new
    layout = vocabulary_gaps(old) ^ vocabulary_gaps(new)
    declared = _declaration_gaps(old) ^ _declaration_gaps(new)
    before, after = _reworded(old, declared, layout), _reworded(new, declared, layout)
    return without_one_sided_definitions(
        with_undescribed_unions(after, with_undecided_alignments(after, before)),
        with_undescribed_unions(before, with_undecided_alignments(before, after)),
    )


def _declaration_gaps(snap: AbiSnapshot) -> frozenset[str]:
    return frozenset() if snap.from_headers else vocabulary_gaps(snap)


def _reworded(
    snap: AbiSnapshot, declared: frozenset[str], layout: frozenset[str]
) -> AbiSnapshot:
    """*snap* with its declarations and its debug layout, each from its own
    source of evidence, without the *declared* and *layout* words."""
    basic = _without(snap.declarations.debug_layout, layout)
    advanced = _without(snap.declarations.debug_advanced, layout)
    declarations: Any = dataclasses.replace(
        snap.declarations, debug_layout=None, debug_advanced=None
    )
    reworded = _without(declarations, declared)
    slots = snap.resolved_slot_types
    if slots and declared:
        slots = _reworded_slots(slots, declared)
    if (
        reworded is declarations
        and slots is snap.resolved_slot_types
        and basic is snap.declarations.debug_layout
        and advanced is snap.declarations.debug_advanced
    ):
        return snap
    if NAMESPACE in declared:
        reworded = _once_each(reworded)
    reworded = dataclasses.replace(
        reworded, debug_layout=basic, debug_advanced=advanced
    )
    result = copy.copy(snap)
    ir = snap.semantic_ir
    assert ir is not None  # its store is what was just read
    object.__setattr__(result, "semantic_ir", ir.attached(reworded))
    result.resolved_slot_types = slots
    result.invalidate_indexes()
    return result


def _reworded_slots(slots: dict[str, str], missing: frozenset[str]) -> dict[str, str]:
    """The resolved type of each slot, which must use the words of the declared
    types beside it. Slots that lose their scope and then share a key are left
    out: neither answers for the other."""
    if NAMESPACE in missing:
        shared = Counter(without_scopes(key) for key in slots)
        slots = {k: v for k, v in slots.items() if shared[without_scopes(k)] == 1}
    said: dict[str, str] = _without(slots, missing)
    return said


def _without(value: Any, missing: frozenset[str]) -> Any:
    for gap, kept, respell in (
        (ATOMIC, _NAMES, without_atomics),
        (RVALUE_REFERENCE, _NAMES, lambda s: s.replace("&&", "&")),
        (NAMESPACE, _SYMBOLS, without_scopes),
    ):
        if gap in missing:
            value = _Rewording(
                kept,
                respell,
                unscoped=gap == NAMESPACE,
                unreferenced=gap == RVALUE_REFERENCE,
            ).of(value)
    return value


def _once_each(declarations: Any) -> Any:
    """Types that share their unqualified name are no longer told apart."""
    result = copy.copy(declarations)
    for kind in ("types", "enums"):
        found: dict[str, list[Any]] = {}
        for entry in getattr(declarations, kind):
            found.setdefault(entry.name, []).append(entry)
        setattr(result, kind, [same[0] for same in found.values() if len(same) == 1])
    return result


@dataclasses.dataclass
class _Rewording:
    """Rebuilds the parts of a value whose text changes; shares the rest."""

    kept: frozenset[str]
    respell: Callable[[str], str]
    unscoped: bool
    unreferenced: bool
    done: dict[int, tuple[Any, Any]] = dataclasses.field(default_factory=dict)

    def of(self, value: Any) -> Any:
        if value is ParamKind.RVALUE_REF and self.unreferenced:
            return ParamKind.REFERENCE
        if isinstance(value, Enum) or value is None:
            return value
        if isinstance(value, str):
            respelled = self.respell(value)
            return value if respelled == value else respelled
        if isinstance(value, EntityId):
            return None if self.unscoped else value
        if not isinstance(value, (list, tuple, dict, set, frozenset)) and not (
            dataclasses.is_dataclass(value)
        ):
            return value
        known = self.done.get(id(value))
        if known is None:
            known = self.done[id(value)] = (value, self._rebuilt(value))
        return known[1]

    def _rebuilt(self, value: Any) -> Any:
        if isinstance(value, dict):
            pairs = {
                (self.of(k) if self.unscoped else k): self.of(v)
                for k, v in value.items()
            }
            same = len(pairs) == len(value) and all(
                k in value and value[k] is v for k, v in pairs.items()
            )
            return value if same else pairs
        if isinstance(value, (list, tuple, set, frozenset)):
            items = [self.of(item) for item in value]
            if all(a is b for a, b in zip(items, value, strict=True)):
                return value
            if hasattr(value, "_fields"):  # a named tuple takes its items apart
                return type(value)(*items)
            return type(value)(items)
        reworded = {}
        for name in (f.name for f in dataclasses.fields(value)):
            if name in self.kept:
                continue
            part = getattr(value, name)
            if (said := self.of(part)) is not part:
                reworded[name] = said
        if not reworded:
            return value
        result = copy.copy(value)
        for name, said in reworded.items():
            object.__setattr__(result, name, said)
        return result
