# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Pure virtual methods on the public surface of a debug-information dump.

A pure virtual has no exported symbol, so export evidence never places it on
the surface, and only a header says that it is declared publicly. It is still
part of the contract of its class: a client calls and overrides it through the
vtable. It is therefore public exactly when its class is, and the types in its
signature are reachable through it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from ..diff_cxx_rules import owner_class_of
from ..model.surface_facts import (
    in_public_contract,
    in_public_surface,
    is_confirmed_false,
)

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from .public_surface_index import PublicSurface

__all__ = ["pure_virtual_seeds"]


def pure_virtual_seeds(
    snap: AbiSnapshot,
    surface: PublicSurface,
    signature_types: Callable[[Function], set[str]],
    walk: Callable[[set[str]], None],
) -> set[str]:
    """Admit the pure virtuals of every public class to *surface*, *walk* the
    types their signatures name, and repeat for the classes that reaches.
    Returns those type names."""
    waiting = [
        (fn, owner)
        for fn in snap.declarations.functions
        if fn.is_pure_virtual
        and not in_public_surface(fn)
        and not is_confirmed_false(in_public_contract(fn))
        and (owner := owner_class_of(fn)) is not None
    ]
    seeds: set[str] = set()
    while reached := [fn for fn, owner in waiting if owner in surface.public_types]:
        waiting = [w for w in waiting if w[1] not in surface.public_types]
        found: set[str] = set()
        for fn in reached:
            surface.public_symbols |= {fn.name, fn.mangled} & surface.all_symbols
            found |= signature_types(fn)
        seeds |= found
        walk(found)
    return seeds
