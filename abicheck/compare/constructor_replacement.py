# SPDX-License-Identifier: Apache-2.0
"""Read a constructor's removal and addition as one changed parameter list.

A constructor's linker name holds its parameter types, so ``Timer(int)``
becoming ``Timer(long)`` removes one function and adds another.
``parameter_replacement`` reads such a pair as ``FUNC_PARAMS_CHANGED`` for an
ordinary function by its declared name. A constructor has no name of its own;
the class identifies it, and only while the class declares one constructor
that is neither a copy nor a move constructor: the pair holds when each side
declares exactly one, in the same header. A class with a second constructor,
a deleted replacement and a class template keep the removal and the addition.

A constructor whose symbols the new library still exports was not replaced: it
is graded before the pairing, which skips it, so a pair stays ``BREAKING``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.execution_cache import memoized
from ..model.mangled_name import itanium_scope_components
from ..model.synthetic_key import is_synthetic_ctor_key, synthetic_ctor_owner
from .parameter_replacement import (
    EXPORT_KEPT_RULE,
    declared_types,
    declaring_header,
    reaches_only_old_types,
)
from .special_member_owner import owner_names

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.change import Change

__all__ = ["constructed_class", "copies_or_moves", "pair_constructor_replacements"]


def constructed_class(function: Function) -> str | None:
    """The class *function* constructs, or ``None`` when it is no constructor
    of an ordinary class."""
    return _class_constructed_by(function.mangled)


@memoized(maxsize=1 << 16)
def _class_constructed_by(symbol: str) -> str | None:
    if is_synthetic_ctor_key(symbol):
        owner = synthetic_ctor_owner(symbol)
    else:
        parts = itanium_scope_components(symbol)
        if not parts or parts[-1] != "{ctor}":
            return None
        owner = "::".join(parts[:-1])
    return owner if owner and "<" not in owner else None


def copies_or_moves(function: Function, owner: str) -> bool:
    if len(function.params) != 1 or "&" not in function.params[0].type:
        return False
    words = function.params[0].type.replace("&", " ").split()
    named = [w for w in words if w not in ("const", "volatile", "struct", "class")]
    return len(named) == 1 and named[0].rpartition("::")[2] == owner.rpartition("::")[2]


def _sole_constructors(side: AbiSnapshot) -> dict[str, Function]:
    """``{class: its constructor}`` where the class declares exactly one,
    copy and move constructors aside."""
    found: dict[str, Function | None] = {}
    named = owner_names(side)
    for function in side.declarations.functions:
        owner = named(constructed_class(function))
        if (
            owner is None
            or function.is_compiler_generated is True
            or copies_or_moves(function, owner)
        ):
            continue
        found[owner] = None if owner in found else function
    return {owner: f for owner, f in found.items() if f is not None}


def pair_constructor_replacements(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* with each provable pair replaced by one ``FUNC_PARAMS_CHANGED``."""
    if not (old.from_headers and new.from_headers):
        return changes
    removed = {
        c.symbol: c
        for c in changes
        if c.kind is ChangeKind.FUNC_REMOVED and c.modulation_rule != EXPORT_KEPT_RULE
    }
    added = {c.symbol for c in changes if c.kind is ChangeKind.FUNC_ADDED}
    if not removed or not added:
        return changes
    before, after = _sole_constructors(old), _sole_constructors(new)
    replaced: dict[str, Change] = {}
    consumed: set[str] = set()
    known: frozenset[str] | None = None
    for owner in before.keys() & after.keys():
        was, now = before[owner], after[owner]
        if was.mangled not in removed or now.mangled not in added:
            continue
        old_types, new_types = (
            [p.type for p in was.params],
            [p.type for p in now.params],
        )
        if (
            old_types == new_types
            or now.is_deleted is True
            or declaring_header(was) != declaring_header(now)
        ):
            continue
        if known is None:
            known = declared_types(old)
        if not reaches_only_old_types(now, f"{owner}::{was.name}", known):
            continue
        before_text, after_text = (f"({', '.join(t)})" for t in (old_types, new_types))
        replaced[was.mangled] = make_change(
            ChangeKind.FUNC_PARAMS_CHANGED,
            symbol=was.mangled,
            name=was.name,
            old=before_text,
            new=after_text,
            description=(
                f"Parameters changed: constructor of {owner}: "
                f"{before_text} -> {after_text}"
            ),
            entity_id=removed[was.mangled].entity_id,
        )
        consumed.add(now.mangled)
    return [
        replaced.get(c.symbol, c) if c.kind is ChangeKind.FUNC_REMOVED else c
        for c in changes
        if not (c.kind is ChangeKind.FUNC_ADDED and c.symbol in consumed)
    ]
