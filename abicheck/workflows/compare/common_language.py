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

"""Read both sides of a comparison in one language.

Without a declared language each side's headers decide it alone, and headers
with no sign of either are read as C. One ``noexcept`` or a first constructor in
one release then has the two releases read as different languages, and what
only the language decides reads as a change of the library: the linkage of
every plain declaration, the implicit members of every struct. A real change,
such as a struct that stops being trivially copyable, goes unseen.

So when one side is C++ and nothing shows that the other is C, the other is
read again as C++. A library that exports the plain name of a function shows
it, unless the other side declares that function ``extern "C"``: then C++
programs call it, and they read both headers as C++.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING

from ...errors import SnapshotError
from ...extract.headers.undecided_language import undecided_headers_are_cxx
from ...model.header_lang_mode import read_as_c_beside_cxx
from ...model.surface_facts import is_binary_exported

if TYPE_CHECKING:
    from ...model.snapshot import AbiSnapshot
    from ..artifact.execute import SideResolution

__all__ = ["resolve_in_common_language"]

_logger = logging.getLogger(__name__)


def _exports_a_c_function(snapshot: AbiSnapshot) -> bool:
    """Whether the library exports a declared function under its plain name."""
    return any(
        f.is_extern_c and is_binary_exported(f) for f in snapshot.declarations.functions
    )


def _shares_a_c_function(own: AbiSnapshot, peer: AbiSnapshot) -> bool:
    """Whether *peer* declares for C++ callers a function *own* exports as C."""
    offered = {f.name for f in peer.declarations.functions if f.declared_extern_c}
    return any(
        f.name in offered and f.is_extern_c and is_binary_exported(f)
        for f in own.declarations.functions
    )


def _members(snapshot: AbiSnapshot) -> set[tuple[str, str]]:
    """Every field and enumerator, beside the name of its type."""
    d = snapshot.declarations
    return {(t.name, f.name) for t in d.types for f in t.fields} | {
        (e.name, m.name) for e in d.enums for m in e.members
    }


def _keeps_every_declaration(before: AbiSnapshot, after: AbiSnapshot) -> bool:
    """Whether *after* still has what *before* declares.

    A header that is not valid C++ can be left out of a parse rather than fail
    it, and another frontend can step in for one that failed.
    """
    old, new = before.declarations, after.declarations
    return (
        before.ast_producer == after.ast_producer
        and all(
            {d.name for d in ours} <= {d.name for d in theirs}
            for ours, theirs in (
                (old.functions, new.functions),
                (old.variables, new.variables),
                (old.types, new.types),
                (old.enums, new.enums),
            )
        )
        and old.typedefs.keys() <= new.typedefs.keys()
        and old.constants.keys() <= new.constants.keys()
        and _members(before) <= _members(after)
    )


def _in_the_peers_language(
    own: SideResolution,
    peer: SideResolution,
    resolve: Callable[[], SideResolution] | None,
) -> SideResolution:
    if (
        resolve is None
        or not read_as_c_beside_cxx(
            own.snapshot.ast_toolchain, peer.snapshot.ast_toolchain
        )
        or (
            _exports_a_c_function(own.snapshot)
            and not _shares_a_c_function(own.snapshot, peer.snapshot)
        )
    ):
        return own
    try:
        with undecided_headers_are_cxx():
            again = resolve()
    except SnapshotError as exc:
        _logger.debug("headers read as C are not valid C++: %s", exc)
        return own
    if read_as_c_beside_cxx(
        again.snapshot.ast_toolchain, peer.snapshot.ast_toolchain
    ) or not _keeps_every_declaration(own.snapshot, again.snapshot):
        return own
    return again


def resolve_in_common_language(
    old: SideResolution,
    new: SideResolution,
    resolve_old: Callable[[], SideResolution] | None,
    resolve_new: Callable[[], SideResolution] | None,
) -> tuple[SideResolution, SideResolution]:
    """*old* and *new*, with a side guessed to be C read as C++ if the other is.

    A resolver is ``None`` for a side that cannot be read again (a stored
    snapshot). Declared languages and a C ``-std=`` of the build are kept.
    """
    return (
        _in_the_peers_language(old, new, resolve_old),
        _in_the_peers_language(new, old, resolve_new),
    )
