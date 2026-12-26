# SPDX-License-Identifier: Apache-2.0
"""Overload sets that lost one member and gained another in one release.

A member present on both sides under one linker name, or a constructor paired
across a respelled key, is the same overload however its parameters are
written. A constructor the compiler generates is no overload the header offers
beside the declared ones: CastXML lists it and Clang does not.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .finding_identity.ctor_dtor import iter_matched_function_pairs
from .overload_set_key import function_overload_set_key
from .overload_signature import OverloadKey, member_keys
from .template_surface import qualified_name_lookup, reconciled_public_functions

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function

__all__ = ["ReroutedSet", "rerouted_overload_sets"]


@dataclass(frozen=True)
class ReroutedSet:
    stem: str
    old: set[OverloadKey]
    new: set[OverloadKey]
    removed: int
    added: int


def rerouted_overload_sets(old: AbiSnapshot, new: AbiSnapshot) -> Iterator[ReroutedSet]:
    """Every overload set with a removed and an added member, by name."""
    before, after = reconciled_public_functions(old, new)
    kept = {
        id(function)
        for _, *pair in iter_matched_function_pairs(
            {f.mangled: f for f in before}, {f.mangled: f for f in after}, (old, new)
        )
        for function in pair
    }
    old_sets, new_sets = _by_stem(old, before), _by_stem(new, after)
    for stem in sorted(old_sets.keys() & new_sets.keys()):
        old_members, new_members = old_sets[stem], new_sets[stem]
        # A real overload set has two members on some side: 1->1 is a
        # signature change, and C has no overloading. Functions are counted,
        # not keys, so overloads that share a parameter list all count.
        if len(old_members) < 2 and len(new_members) < 2:
            continue
        # Export-table stubs carry no parameters: key them on their mangling.
        keys = member_keys([*old_members, *new_members])
        old_keys = {keys[id(f)] for f in old_members}
        new_keys = {keys[id(f)] for f in new_members}
        gone = {keys[id(f)] for f in old_members if id(f) not in kept}
        came = {keys[id(f)] for f in new_members if id(f) not in kept}
        removed, added = len(gone - new_keys), len(came - old_keys)
        if removed and added:
            yield ReroutedSet(stem, old_keys, new_keys, removed, added)


def _by_stem(side: AbiSnapshot, functions: list[Function]) -> dict[str, list[Function]]:
    name_of = qualified_name_lookup(side)
    sets: dict[str, list[Function]] = {}
    for function in functions:
        if function.is_compiler_generated is not True:
            key = function_overload_set_key(function, name_of(function))
            sets.setdefault(key, []).append(function)
    return sets
