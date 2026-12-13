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

"""ADR-096 ``bare_typedef_index_collision``: a bare-name typedef index entry
moved only because a non-library alias of the same leaf name changed.

The bare indexes key aliases by their unqualified name, so a standard
library ``size_type`` moving shows up as the library's own ``size_type``
moving. The entry is out of scope only when the qualified index moved
(the caller passes its library leaves) and no library alias with that leaf
changed."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from abicheck.compare.surface_delta import SurfaceDifference
from abicheck.name_classification import is_non_abi_surface_type

__all__ = ["is_bare_typedef_index_collision", "library_typedef_leaves"]

#: Typedef indexes keyed by the alias's bare (unqualified) name.
_BARE_TYPEDEF_INDEXES = frozenset({"typedefs", "extensions.abicheck.typedef_origins"})

MapEntry = Callable[[SurfaceDifference], "tuple[str, str] | None"]


def library_typedef_leaves(
    map_entry: MapEntry,
    differences: Iterable[SurfaceDifference],
    *,
    exclude_stdlib_namespaces: bool,
) -> frozenset[str]:
    """Leaf names of the library aliases the qualified index changed."""
    out: set[str] = set()
    for diff in differences:
        entry = map_entry(diff)
        if entry is None or entry[0] != "typedefs_qualified":
            continue
        if is_non_abi_surface_type(
            entry[1], exclude_stdlib_namespaces=exclude_stdlib_namespaces
        ):
            continue
        out.add(entry[1].rsplit("::", 1)[-1])
    return frozenset(out)


def is_bare_typedef_index_collision(
    entry: tuple[str, str] | None, library_leaves: frozenset[str] | None
) -> bool:
    """*entry* is a bare-index alias no changed library alias explains."""
    return (
        library_leaves is not None
        and entry is not None
        and entry[0] in _BARE_TYPEDEF_INDEXES
        and "::" not in entry[1]
        and entry[1] not in library_leaves
    )
