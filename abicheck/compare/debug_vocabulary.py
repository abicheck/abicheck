# SPDX-License-Identifier: Apache-2.0
"""Compare two debug-info views in the vocabulary both of them have.

DWARF before 5 has no ``_Atomic``, before 4 no rvalue reference, GCC's strict
DWARF 2 no namespace and its ``-flto`` before 8 no template arguments: the
producer writes ``int``, ``T &``, an unqualified ``T`` and ``box`` in their place. When only one side was built that way, the
difference is one of notation, not of the library. The richer side is then
read in the poorer side's words, so every detector sees like against like, and
a real edit that both sides can express is still found.
"""

from __future__ import annotations

import copy
import dataclasses
from collections import Counter
from collections.abc import Callable, Set
from enum import Enum
from typing import Any

from ..model import AbiSnapshot, ParamKind
from ..model.debug_vocabulary import (
    ATOMIC,
    ATOMIC_TYPEDEFS,
    FRONT_END,
    NAMESPACE,
    RVALUE_REFERENCE,
    vocabulary_gaps,
    without_scopes,
)
from ..model.export_entity_name import strip_template_args
from ..model.identity import EntityId
from ..model.semantic_ir import SemanticIR
from .atomic_typedefs import AtomicTypedefs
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
    atomics = [AtomicTypedefs(), AtomicTypedefs()]
    if {ATOMIC, ATOMIC_TYPEDEFS} & (declared | layout):
        atomics = AtomicTypedefs.of(old, new)
    before = _reworded(old, declared, layout, atomics[0])
    after = _reworded(new, declared, layout, atomics[1])
    if declared & {NAMESPACE, FRONT_END}:
        before, after = _told_apart(before, after)
    if declared & {ATOMIC, ATOMIC_TYPEDEFS}:
        before, after = _with_shared_atomic_typedefs(before, after, atomics)
    return without_one_sided_definitions(
        with_undescribed_unions(after, with_undecided_alignments(after, before)),
        with_undescribed_unions(before, with_undecided_alignments(before, after)),
    )


def _with_shared_atomic_typedefs(
    old: AbiSnapshot, new: AbiSnapshot, atomics: list[AtomicTypedefs]
) -> tuple[AbiSnapshot, AbiSnapshot]:
    """*old* and *new* without the typedefs of atomic types one of them lost."""
    one_sided = old.declarations.typedefs.keys() ^ new.declarations.typedefs
    names = set[str]()
    for side in atomics:
        names |= (side.targets.keys() | side.behind) & one_sided
    return _without_typedefs(old, names), _without_typedefs(new, names)


def _declaration_gaps(snap: AbiSnapshot) -> frozenset[str]:
    return frozenset() if snap.from_headers else vocabulary_gaps(snap)


def _reworded(
    snap: AbiSnapshot,
    declared: frozenset[str],
    layout: frozenset[str],
    atomics: AtomicTypedefs,
) -> AbiSnapshot:
    """*snap* with its declarations and its debug layout, each from its own
    source of evidence, without the *declared* and *layout* words."""
    basic = _without(snap.declarations.debug_layout, layout, atomics)
    advanced = _without(snap.declarations.debug_advanced, layout, atomics)
    declarations: Any = dataclasses.replace(
        snap.declarations, debug_layout=None, debug_advanced=None
    )
    reworded = _without(declarations, declared, atomics)
    slots = snap.resolved_slot_types
    if slots and declared:
        slots = _reworded_slots(slots, declared, atomics)
    if (
        reworded is declarations
        and slots is snap.resolved_slot_types
        and basic is snap.declarations.debug_layout
        and advanced is snap.declarations.debug_advanced
    ):
        return snap
    reworded = dataclasses.replace(
        reworded, debug_layout=basic, debug_advanced=advanced
    )
    result = _over(snap, reworded)
    result.resolved_slot_types = slots
    return result


def _reworded_slots(
    slots: dict[str, str], missing: frozenset[str], atomics: AtomicTypedefs
) -> dict[str, str]:
    """The resolved type of each slot, which must use the words of the declared
    types beside it. Slots that lose their scope or template arguments and then
    share a key are left out: neither answers for the other."""
    for gap, respell in ((NAMESPACE, without_scopes), (FRONT_END, _without_front_end)):
        if gap in missing:
            shared = Counter(respell(key) for key in slots)
            slots = {k: v for k, v in slots.items() if shared[respell(k)] == 1}
            slots = _without(slots, frozenset({gap}), atomics)
    said: dict[str, str] = _without(slots, missing - {NAMESPACE, FRONT_END}, atomics)
    return said


def _without(value: Any, missing: frozenset[str], atomics: AtomicTypedefs) -> Any:
    for gap, kept, respell in (
        (ATOMIC, _NAMES, atomics.respell),
        (RVALUE_REFERENCE, _NAMES, lambda s: s.replace("&&", "&")),
        (NAMESPACE, _SYMBOLS, without_scopes),
        (FRONT_END, _SYMBOLS, _without_front_end),
    ):
        if gap in missing:
            value = _Rewording(
                kept,
                respell,
                unscoped=gap in (NAMESPACE, FRONT_END),
                unreferenced=gap == RVALUE_REFERENCE,
            ).of(value)
    return value


def _without_front_end(spelling: str) -> str:
    if spelling == "class":
        return "struct"
    return spelling if "<" not in spelling else strip_template_args(spelling)


def _told_apart(old: AbiSnapshot, new: AbiSnapshot) -> tuple[AbiSnapshot, AbiSnapshot]:
    """*old* and *new* without the types whose name either gives to several."""
    shared: dict[str, set[str]] = {}
    for kind in ("types", "enums"):
        shared[kind] = set()
        for snap in (old, new):
            names = Counter(entry.name for entry in getattr(snap.declarations, kind))
            shared[kind].update(name for name, count in names.items() if count > 1)
    return _dropping(old, shared), _dropping(new, shared)


def _without_typedefs(snap: AbiSnapshot, names: Set[str]) -> AbiSnapshot:
    """*snap* without the typedefs *names* and the unnamed types they name."""
    store = snap.declarations
    if names.isdisjoint(store.typedefs):
        return snap
    declarations = copy.copy(store)
    for kind in ("typedefs", "typedefs_qualified", "typedef_entity_ids"):
        kept = {k: v for k, v in getattr(store, kind).items() if k not in names}
        setattr(declarations, kind, kept)
    for kind in ("types", "enums"):
        entries = [e for e in getattr(store, kind) if e.name not in names]
        setattr(declarations, kind, entries)
    return _over(snap, declarations)


def _dropping(snap: AbiSnapshot, shared: dict[str, set[str]]) -> AbiSnapshot:
    declarations = copy.copy(snap.declarations)
    for kind, names in shared.items():
        kept = [e for e in getattr(declarations, kind) if e.name not in names]
        setattr(declarations, kind, kept)
    return _over(snap, declarations)


def _over(snap: AbiSnapshot, declarations: Any) -> AbiSnapshot:
    """*snap* with *declarations* in place of its own, and with no projection of
    them: one was made from the words *declarations* no longer has."""
    result = copy.copy(snap)
    ir = SemanticIR(declarations=declarations, canonical=False)
    object.__setattr__(result, "semantic_ir", ir)
    result.invalidate_indexes()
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
