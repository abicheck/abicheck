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

"""What the linked source surface says about an export no public declaration maps to.

Used by ``buildsource.source_link._classify_non_public_exports``: the private and
protected members that the public headers declare, and the project's own
namespaces.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from abicheck.buildsource.source_abi import (
        SourceAbiSurface,
        SourceAbiTu,
        SourceEntity,
    )

#: The surface root that lists the linker names of the private and protected
#: members declared in public headers. Kept on the surface so that a relink
#: against a new export set (``merge``) can classify them too.
NON_PUBLIC_MEMBERS_ROOT = "non_public_members"


def record_non_public_members(
    surface: SourceAbiSurface, tus: Iterable[SourceAbiTu]
) -> None:
    """Fold each TU's non-public member names into *surface*'s roots."""
    names = {name for tu in tus for name in tu.non_public_members}
    if names:
        surface.roots[NON_PUBLIC_MEMBERS_ROOT] = sorted(names)


def non_public_member_entities(surface: SourceAbiSurface | None) -> list[SourceEntity]:
    """The recorded members as entities the linker's export matching accepts."""
    if surface is None:
        return []
    # Imported here: ``buildsource`` imports this module while it loads.
    from abicheck.buildsource.source_abi import SourceEntity

    return [
        SourceEntity(id=name, kind="function", qualified_name=name, mangled_name=name)
        for name in surface.roots.get(NON_PUBLIC_MEMBERS_ROOT, [])
    ]


def source_namespace_roots(surface: SourceAbiSurface | None) -> set[str]:
    if surface is None:
        return set()
    roots: set[str] = set()
    for bucket in surface.reachable_buckets().values():
        for entity in bucket:
            name = entity.qualified_name
            if not name or "::" not in name:
                continue
            root = name.split("::", 1)[0]
            if root not in {"std", "__gnu_cxx"}:
                roots.add(root)
    return roots


def belongs_to_source_namespace(demangled: str, roots: set[str]) -> bool:
    if not demangled or "::" not in demangled or not roots:
        return False
    return demangled.split("::", 1)[0] in roots


def looks_like_cpp_export(sym: str) -> bool:
    return sym.startswith("_Z") or sym.startswith("__Z")


def looks_like_c_export(sym: str) -> bool:
    return bool(sym) and not looks_like_cpp_export(sym)


def is_c_export_without_public_decl(sym: str) -> bool:
    """Best-effort bucket for C exports with no public source declaration."""
    return looks_like_c_export(sym) and bool(sym)
