# SPDX-License-Identifier: Apache-2.0
"""Pair a removed and an added constructor that are one declaration.

CastXML gives a constructor no linker name, so its key holds the written
parameter types (``__abicheck_ctor__K(int)``). A parameter written through an
alias (``K(Num)``) then reads as another constructor.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.declarations import Function
from ..model.snapshot import AbiSnapshot
from ..model.synthetic_key import synthetic_ctor_owner
from .cxx_type_identity import Scope
from .slot_types import SlotTypes, Written

_REMOVED = frozenset({ChangeKind.FUNC_REMOVED, ChangeKind.INLINE_FUNCTION_REMOVED})
_ADDED = frozenset({ChangeKind.FUNC_ADDED})


def _written(fn: Function) -> list[Written]:
    return [Written(p.type, p.type_abi_fact, p.type_identities_fact) for p in fn.params]


def _same(old: Function, new: Function, owner: str, index: SlotTypes) -> bool:
    before, after = _written(old), _written(new)
    scope = Scope(owner, "<" in owner)
    return (len(before), old.is_deleted) == (len(after), new.is_deleted) and all(
        a.spelling == b.spelling or index.same(a, b, scope, parameter=True)
        for a, b in zip(before, after)
    )


def respelled_constructors(
    old: Iterable[Function], new: Iterable[Function], index: SlotTypes
) -> Iterator[tuple[Function, Function]]:
    """Each old constructor with the new one that respells its parameters."""
    owned = [
        (owner, fn)
        for fn in new
        if (owner := synthetic_ctor_owner(fn.mangled)) is not None
    ]
    kept = {fn.mangled for _, fn in owned}
    for before in old:
        owner = synthetic_ctor_owner(before.mangled)
        if owner is None or before.mangled in kept:
            continue
        for at, (other, after) in enumerate(owned):
            if other == owner and _same(before, after, owner, index):
                yield before, after
                del owned[at]
                break


def _declared(
    changes: list[Change], snapshot: AbiSnapshot, kinds: frozenset[ChangeKind]
) -> list[Function]:
    return [
        fn
        for change in changes
        if change.kind in kinds and synthetic_ctor_owner(change.symbol)
        if (fn := snapshot.function_map.get(change.symbol)) is not None
    ]


def drop_respelled_constructors(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot, index: SlotTypes
) -> list[Change]:
    """*changes* without the two halves of each respelled constructor."""
    removed = _declared(changes, old, _REMOVED)
    if not removed:
        return changes
    added = _declared(changes, new, _ADDED)
    paired: set[tuple[ChangeKind, str]] = set()
    for before, after in respelled_constructors(removed, added, index):
        paired |= {(kind, before.mangled) for kind in _REMOVED}
        paired |= {(kind, after.mangled) for kind in _ADDED}
    return [c for c in changes if (c.kind, c.symbol) not in paired]
