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

"""The new side of a virtual that became pure.

A virtual that becomes ``= 0`` loses its definition and so its exported
symbol, which takes it off the new side's export-narrowed public surface. Its
only record there is the declaration: the header's, or DWARF's in-class
declaration DIE (``Function.is_pure_virtual``).
The method-qualifier detector pairs the old virtual with that declaration to
report ``func_virtual_became_pure`` instead of reading a bare removal.

A virtual that is pure on both sides has a symbol on neither. A header places
it on the public surface; debug information alone does not, so
:func:`pure_virtual_pair_changes` pairs the two declarations when their class is
one an exported symbol uses.
"""

from __future__ import annotations

from collections.abc import Container
from typing import TYPE_CHECKING

from ..diff_cxx_rules import owner_class_of
from ..model.surface_facts import in_public_contract, is_confirmed_false

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.change import Change

__all__ = ["PureVirtualPeers", "pure_virtual_pair_changes"]


class PureVirtualPeers:
    """Look up, by mangled name, the pure virtual declaration a side records
    for an old virtual. The side's full function map is read on first use
    only: most comparisons never ask."""

    def __init__(self, snapshot: AbiSnapshot) -> None:
        self._snapshot = snapshot
        self._functions: dict[str, Function] | None = None

    def of(self, old: Function) -> Function | None:
        """*old*'s pure virtual peer on this side, or ``None``."""
        if not old.is_virtual:
            return None
        if self._functions is None:
            self._functions = self._snapshot.function_map
        peer = self._functions.get(old.mangled)
        # A pure declaration has no symbol, so export evidence says nothing
        # about it; one the side explicitly places outside its public
        # contract (an excluded header, a non-public declaration) stays out.
        if (
            peer is None
            or not peer.is_pure_virtual
            or is_confirmed_false(in_public_contract(peer))
        ):
            return None
        return peer


def pure_virtual_pair_changes(
    old: AbiSnapshot, new: AbiSnapshot, compared: Container[str], is_llp64: bool
) -> list[Change]:
    """Signature changes of the methods that are pure virtual on both sides
    and not among the already *compared* functions.

    The caller and the overrider agree on the signature through the class
    alone, and the return type is not part of the mangled name.
    """
    from .function_pair import compare_function_pair
    from .function_signature import function_signature_index
    from .public_surface import public_functions
    from .type_impact import TypeImpact

    pure = [f for f in old.declarations.functions if f.is_pure_virtual]
    if not pure:
        return []
    old_functions, new_functions = old.function_map, new.function_map
    pairs = [
        (f, peer)
        for f in pure
        if (mangled := f.mangled) not in compared
        and old_functions.get(mangled) is f
        and (peer := new_functions.get(mangled)) is not None
        and peer.is_pure_virtual
        and not is_confirmed_false(in_public_contract(f))
        and not is_confirmed_false(in_public_contract(peer))
    ]
    if not pairs:
        return []
    signatures = (
        function_signature_index(old.canonical_ir, [f for f, _ in pairs]),
        function_signature_index(new.canonical_ir, [f for _, f in pairs]),
    )
    found = [
        (f, changes)
        for f, peer in pairs
        if (
            changes := compare_function_pair(
                f.mangled,
                f,
                peer,
                is_llp64=is_llp64,
                signatures=signatures,
                snapshots=(old, new),
            )
        )
    ]
    if not found:
        return []
    impact = TypeImpact(old, public_functions(old), new=new)
    return [
        change
        for f, changes in found
        if (owner := owner_class_of(f)) and impact.symbols_for(owner)
        for change in changes
    ]
