# SPDX-License-Identifier: Apache-2.0
"""Pair one constructor whose parameter is spelled through an alias on one side.

CastXML gives a constructor no linker name, so its key holds the written
parameter types: ``W(int)`` and, once the header says ``typedef int Ms``,
``W(Ms)``. Both declare the constructor the library exports as ``_ZN1WC1Ei``.
Two constructors are one declaration when the types of all their parameters are
proven equal, each name looked up on its own side in the class's scope
(``compare/slot_types.py``). The pair is made where declarations are matched, so
every other property of the constructor is still compared.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from ...model.comparison_memo import comparison_memoized_pair
from ...model.synthetic_key import synthetic_ctor_owner
from ..cxx_type_identity import Scope
from ..slot_types import SlotPair, SlotTypes, written_param

if TYPE_CHECKING:
    from ...model import AbiSnapshot, Function

__all__ = ["respelled_constructor_pairs"]


def _by_owner(functions: Mapping[str, Function]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for key in functions:
        if (owner := synthetic_ctor_owner(key)) is not None:
            found.setdefault(owner, []).append(key)
    return found


def _same_parameters(
    old: Function, new: Function, owner: str, types: SlotTypes
) -> bool:
    if len(old.params) != len(new.params) or old.is_variadic != new.is_variadic:
        return False
    scope = Scope(owner, "<" in owner)
    return all(
        types.same[SlotPair(written_param(a), written_param(b), scope, True)]
        for a, b in zip(old.params, new.params, strict=True)
    )


def respelled_constructor_pairs(
    old_unmatched: Mapping[str, Function],
    new_unmatched: Mapping[str, Function],
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> list[tuple[str, str]]:
    """``(old key, new key)`` of each constructor that only got respelled."""
    added = _by_owner(new_unmatched)
    pairs: list[tuple[str, str]] = []
    # Every per-pair detector asks, and a template library has thousands of
    # constructors: 70 s of an Intel SVS comparison went into five answers.
    types = comparison_memoized_pair(
        "ctor_respelling.types", old, new, lambda: SlotTypes(old, new)
    )
    for owner, keys in _by_owner(old_unmatched).items():
        candidates = added.get(owner, [])
        found = [
            (before, after)
            for before in keys
            for after in candidates
            if _same_parameters(
                old_unmatched[before], new_unmatched[after], owner, types
            )
        ]
        # A class declares one constructor for a list of types; two mean that
        # the snapshot does not tell them apart.
        pairs += [
            (before, after)
            for before, after in found
            if sum(before == a or after == b for a, b in found) == 1
        ]
    return pairs
