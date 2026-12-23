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

"""Tell two declarations that share one L4 identity apart (ADR-041 P1 #5).

``SourceEntity.identity()`` is a mangled name, or a qualified name and signature.
A function with internal linkage is private to its translation unit, so two
headers may each define their own ``static int clamp(int)`` and both get one
identity. :func:`internal_declaration` records what the AST says about such a
function, and :class:`DeclarationCollisions` compares two entities by it, or by
the clang USR when the producer (the clang plugin) stamped one.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from ..model.root_relative_path import project_layout_spelling
from .source_abi import SourceEntity

#: ``SourceEntity.names`` key of :func:`internal_declaration`.
INTERNAL_DECLARATION = "internal_declaration"
_SEPARATOR = "\x1f"


def internal_declaration(file: str, body_hash: str) -> str:
    """The evidence that places one internal-linkage function: the real path of
    its file and its body. Empty when either is unknown, because a relative path
    or a missing definition cannot show that two declarations differ."""
    if not os.path.isabs(file) or not body_hash:
        return ""
    return f"{os.path.realpath(file)}{_SEPARATOR}{body_hash}"


def _distinct(first: SourceEntity, second: SourceEntity) -> bool:
    """Whether the recorded evidence proves two different declarations.

    Evidence only one side has proves nothing. Two internal functions differ when
    both their files and their bodies do: one header reached twice is one
    declaration whatever its macros expand to, and an installed copy of a header
    repeats the same function.
    """
    usr = first.names.get("usr", ""), second.names.get("usr", "")
    if all(usr):
        return usr[0] != usr[1]
    a = first.names.get(INTERNAL_DECLARATION, "").split(_SEPARATOR)
    b = second.names.get(INTERNAL_DECLARATION, "").split(_SEPARATOR)
    return len(a) == len(b) == 2 and a[0] != b[0] and a[1] != b[1]


def _evidence(entity: SourceEntity) -> bool:
    return bool(entity.names.get("usr") or entity.names.get(INTERNAL_DECLARATION))


@dataclass
class DeclarationCollisions:
    """The distinct declarations seen so far, per dedup key and per identity."""

    found: list[dict[str, Any]] = field(default_factory=list)
    _repeats: dict[tuple[str, ...], list[SourceEntity]] = field(default_factory=dict)
    _by_identity: dict[str, list[SourceEntity]] = field(default_factory=dict)

    def is_repeat(self, key: tuple[str, ...], entity: SourceEntity) -> bool:
        """Whether *entity* only re-emits one already routed under *key*."""
        known = self._repeats.get(key)
        if known is None:
            self._repeats[key] = [entity]
            return False
        if any(not _distinct(other, entity) for other in known):
            if _evidence(entity) and not any(_evidence(other) for other in known):
                known.append(entity)
            return True
        known.append(entity)
        return False

    def record(self, identity: str, entity: SourceEntity) -> None:
        """Note *entity* under *identity*, and the collision when it is a
        different declaration from every one already there."""
        if not _evidence(entity):
            return
        known = self._by_identity.setdefault(identity, [])
        if any(not _distinct(other, entity) for other in known):
            return
        if known:
            self.found.append(_collision(identity, known[-1], entity))
        known.append(entity)


def _collision(
    identity: str, first: SourceEntity, second: SourceEntity
) -> dict[str, Any]:
    row = {"identity": identity, "qualified_name": second.qualified_name}
    usr = first.names.get("usr", ""), second.names.get("usr", "")
    if all(usr):
        return {**row, "usr_a": usr[0], "usr_b": usr[1]}
    return {**row, "file_a": _file(first), "file_b": _file(second)}


def _file(entity: SourceEntity) -> str:
    recorded = entity.names[INTERNAL_DECLARATION].split(_SEPARATOR)[0]
    return project_layout_spelling(recorded)


def describe_collision(collision: dict[str, Any]) -> str:
    """The two declarations of one recorded collision, for a finding's text."""
    if "file_a" in collision:
        return (
            f"one in {str(collision['file_a'])!r} and one in "
            f"{str(collision.get('file_b', ''))!r}, each private to the "
            "translation units that include it"
        )
    return (
        f"USR {str(collision.get('usr_a', ''))!r} and "
        f"{str(collision.get('usr_b', ''))!r}"
    )
