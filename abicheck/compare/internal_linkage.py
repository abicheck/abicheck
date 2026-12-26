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

"""One header function that changes between internal and external linkage.

``static inline int f(int v) { ... }`` and ``int f(int v);`` are one function
to whoever includes the header, and two names to a linker: C++ spells the
first with an ``L`` (``_ZL1fi``, ``_ZN2nsL1fEi``), which clang records, and
castxml records no name for it at all. Pairing by name then reads the usual
move of a header helper into the library as a removed function beside an
added one, or as a change of language linkage.

:func:`align_internal_linkage` pairs the two declarations by qualified name
and parameter types and gives the internal one the external one's key. What
the edit does to clients is then left to the detectors that own the facts:
``FUNC_LOST_INLINE`` when the library takes the function over,
``FUNC_BECAME_INLINE`` and the lost export when the header does.
"""

from __future__ import annotations

import dataclasses
from collections import defaultdict

from ..model.availability import FactStatus
from ..model.declarations import Function
from ..model.export_entity_name import entity_name_components, split_qualified
from ..model.member_kind import MemberKind
from ..model.type_label import qualified_spelling

__all__ = ["align_internal_linkage", "has_internal_linkage"]

_Name = tuple[tuple[str, ...], tuple[str, ...]]


def _is_free(fn: Function) -> bool:
    kind = fn.member_kind_fact
    if kind is not None and kind.status is FactStatus.PRESENT:
        return kind.value is MemberKind.FREE
    # C has no member functions; neither has a name marked ``L``.
    return fn.is_extern_c


def has_internal_linkage(fn: Function) -> bool:
    """Whether *fn* is a ``static`` function of a namespace or of a C file.
    ``static`` on a member says that it takes no object, not this."""
    return fn.is_static and _is_free(fn)


def _written_name(fn: Function) -> _Name | None:
    """How a source names *fn*: its path and its parameter types."""
    parsed = entity_name_components(fn.mangled)
    if parsed is not None:
        path = parsed.components
    else:
        written = qualified_spelling(fn.entity_id)
        if written is None:
            return None
        path = split_qualified(written)
    return path, tuple(p.type for p in fn.params)


def align_internal_linkage(
    old_map: dict[str, Function], new_map: dict[str, Function]
) -> tuple[dict[str, Function], dict[str, Function]]:
    """Both surfaces with each internal function under the key of its external
    counterpart on the other side, when that side has exactly one."""
    return (
        _aligned(old_map, new_map),
        _aligned(new_map, old_map),
    )


def _names(written: tuple[str, ...], full: tuple[str, ...]) -> bool:
    """Whether *written* is *full* with scopes left out inside a namespace both
    name: castxml omits every inline namespace, and a mangled name spells it.
    A function at global scope is not taken for one of some namespace."""
    rest = iter(full)
    return (
        len(written) > 1 and written[0] == full[0] and all(p in rest for p in written)
    )


def _aligned(
    side: dict[str, Function], other: dict[str, Function]
) -> dict[str, Function]:
    internal = {
        key: fn
        for key, fn in side.items()
        if has_internal_linkage(fn) and key not in other
    }
    if not internal:
        return side
    external: dict[_Name, list[tuple[tuple[str, ...], str, Function]]]
    external = defaultdict(list)
    for key, fn in other.items():
        if key not in side and not fn.is_static and _is_free(fn):
            if (name := _written_name(fn)) is not None:
                path, params = name
                external[path[-1:], params].append((path, key, fn))
    moved: dict[str, tuple[str, Function]] = {}
    for key, fn in internal.items():
        if (name := _written_name(fn)) is None:
            continue
        path, params = name
        found = [
            (target, peer)
            for outer, target, peer in external.get((path[-1:], params), ())
            if outer == path or _names(path, outer)
        ]
        if len(found) != 1:
            continue
        target, peer = found[0]
        moved[key] = (
            target,
            dataclasses.replace(
                fn,
                mangled=target,
                # Internal linkage has no language ([dcl.link]/1).
                is_extern_c=peer.is_extern_c,
                entity_id=peer.entity_id,
            ),
        )
    if not moved:
        return side
    return dict(moved.get(key, (key, fn)) for key, fn in side.items())
