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

"""Package-shipped include roots in the comparability profile (ADR-050 D2).

An include root that owns no declared header but lies *inside* one that does
-- a vendored dependency the package ships under its own include tree, such
as ``include/eve-2023.2.15/`` next to ``include/svs/`` -- is part of the
compared release, not of the environment it was compiled in. Its contents
are the package's contents: whether it exists, and which version it holds,
is library evolution, the same way adding or deleting a public header is.

So it is fingerprinted as ``pkg:<name>`` (its directory name with any
version suffix stripped), not as the ``ext:`` content hash an environment
root gets, and the comparability gate waives a ``pkg:`` slot present on one
side only. An include root *outside* every owned root (``/usr/include``, a
toolchain or a separately installed dependency) keeps the ``ext:`` content
token, and any difference there still refuses the comparison: that is the
compile environment drifting, which can manufacture findings.

A leaf: path and string logic only, so both the fingerprint
(``comparability_fields``) and the gate (``comparability_sequences``) can
call it without a new import edge.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from ..model.vendored_include_roots import vendored_root_name

__all__ = [
    "PACKAGE_SLOT_PREFIX",
    "drop_one_sided_package_slots",
    "is_package_slot_payload",
    "package_root_name",
    "package_slot_token",
]

#: Token prefix of a package-shipped include root's ``include_sequence`` slot.
PACKAGE_SLOT_PREFIX = "pkg:"


def package_root_name(directory: Path) -> str:
    """*directory*'s name without a trailing ``-<version>`` suffix."""
    return vendored_root_name(directory)


def _is_strictly_inside(path: Path, root: Path) -> bool:
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return rel != Path(".")


def package_slot_token(path: Path, owned_roots: Sequence[Path]) -> str | None:
    """The ``pkg:`` token for *path*, or ``None`` when it is not package-shipped.

    *owned_roots* are the include roots that own a declared header. *path*
    is package-shipped when it lies strictly inside one of them.
    """
    if not any(_is_strictly_inside(path, root) for root in owned_roots):
        return None
    name = package_root_name(path)
    # A name the gate cannot carry (``vendor:compat``) keeps the content-hashed
    # external token rather than emitting a slot every comparison refuses.
    return PACKAGE_SLOT_PREFIX + name if is_package_slot_payload(name) else None


def is_package_slot_payload(payload: str) -> bool:
    """Whether *payload* (a ``pkg:`` token minus its prefix) is well formed:
    a non-empty directory name, never a path or a nested token."""
    return bool(payload) and not any(c in payload for c in "/\\:")


def drop_one_sided_package_slots(
    old: Sequence[str], new: Sequence[str]
) -> tuple[list[str], list[str]]:
    """*old* and *new* slot tokens minus the ``pkg:`` slots only one side has.

    A ``pkg:`` slot both sides hold (by multiplicity) stays in place, so the
    survivors are still compared position by position; every other token is
    kept untouched for the caller's own checks.
    """
    old_pkg = Counter(t for t in old if _is_package_slot(t))
    new_pkg = Counter(t for t in new if _is_package_slot(t))
    return _keep(old, old_pkg & new_pkg), _keep(new, old_pkg & new_pkg)


def _is_package_slot(token: str) -> bool:
    """Whether *token*'s slot kind (the field before its first ``:``) is
    the package-root kind."""
    return token.partition(":")[0] + ":" == PACKAGE_SLOT_PREFIX


def _keep(tokens: Sequence[str], shared: Counter[str]) -> list[str]:
    budget = Counter(shared)
    kept: list[str] = []
    for token in tokens:
        if _is_package_slot(token):
            if budget[token] <= 0:
                continue
            budget[token] -= 1
        kept.append(token)
    return kept
