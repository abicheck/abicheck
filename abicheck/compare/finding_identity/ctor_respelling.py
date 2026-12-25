# SPDX-License-Identifier: Apache-2.0
"""Pair one constructor whose parameter is spelled through a typedef on one side.

CastXML gives a constructor no linker name, so its key holds the written
parameter types: ``W(int)`` and, once the header says ``typedef int Ms``,
``W(Ms)``. Both declare the constructor the library exports as ``_ZN1WC1Ei``.
Each side's parameters are read through that side's typedefs, and a pair holds
only when one unmatched constructor per side has the resulting signature and
the resolved record and enum types agree.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from ...model.special_member_identity import constructor_signature
from ...model.synthetic_key import synthetic_ctor_owner

if TYPE_CHECKING:
    from ...model import AbiSnapshot, Function, Param

__all__ = ["respelled_constructor_pairs"]


def _same_type(old: Param, new: Param) -> bool:
    """Whether the parts a leaf spelling drops (a scope) agree as well."""
    if (old.kind, old.pointer_depth) != (new.kind, new.pointer_depth):
        return False
    was, now = old.type_identities_fact, new.type_identities_fact
    if was is None or now is None or not (was.is_present and now.is_present):
        return old.type == new.type
    return was.value == now.value


def _by_signature(
    functions: Mapping[str, Function], owners: set[str], side: AbiSnapshot
) -> dict[tuple[str, tuple[str, ...]], list[str]]:
    typedefs = side.declarations.typedefs_qualified
    found: dict[tuple[str, tuple[str, ...]], list[str]] = {}
    for key in functions:
        if synthetic_ctor_owner(key) in owners:
            signature = constructor_signature(key, typedefs)
            if signature is not None:
                found.setdefault(signature, []).append(key)
    return found


def respelled_constructor_pairs(
    old_unmatched: Mapping[str, Function],
    new_unmatched: Mapping[str, Function],
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> list[tuple[str, str]]:
    """``(old key, new key)`` of each constructor that only got respelled."""
    owners = {o for k in old_unmatched if (o := synthetic_ctor_owner(k))} & {
        o for k in new_unmatched if (o := synthetic_ctor_owner(k))
    }
    if not owners:
        return []
    before = _by_signature(old_unmatched, owners, old)
    after = _by_signature(new_unmatched, owners, new)
    pairs = []
    for signature, old_keys in before.items():
        new_keys = after.get(signature, [])
        if len(old_keys) != 1 or len(new_keys) != 1:
            continue
        was, now = old_unmatched[old_keys[0]].params, new_unmatched[new_keys[0]].params
        if len(was) == len(now) and all(map(_same_type, was, now)):
            pairs.append((old_keys[0], new_keys[0]))
    return pairs
