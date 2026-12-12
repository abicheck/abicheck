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

"""Versioned vendored include roots a package ships under its own include tree.

A library that vendors a header-only dependency often installs it under a
versioned directory next to its own headers::

    include/
    ├── svs/...                  # the library's own headers
    └── eve-2023.2.15/eve/...    # a vendored dependency

The library's headers write ``#include <eve/...>``, which resolves only with
``include/eve-2023.2.15`` itself on the search path. This module names those
roots (:func:`vendored_child_roots`) so header parsing can infer them the way
it infers ``include/`` itself, and gives each its version-free name
(:func:`vendored_root_name`) so a dependency upgrade (``eve-2023`` ->
``eve-2024``) reads as the same root.

Only a *namespaced* root is inferred: one whose top level holds directories
and no files. A flat file directly in an inferred root (``stdint.h``,
``endian.h``) would be found ahead of the system header of the same name,
the shadowing class ``header_utils._implicit_header_includes`` already
refuses for a package's own interior directories.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from pathlib import Path

__all__ = [
    "INCLUDE_ROOT_NAMES",
    "vendored_child_roots",
    "vendored_root_name",
    "vendored_roots_under",
    "with_vendored_roots",
]

#: Directory names header parsing treats as an include root (``include/``).
INCLUDE_ROOT_NAMES = frozenset({"include", "inc"})

# `<name>-<version>`, the version starting with a digit: `eve-2023.2.15`,
# `boost-1.84`, `fmt-10`. The name may itself contain hyphens.
_VERSIONED_DIR = re.compile(r"^(?P<name>.+?)-(?P<version>\d[\w.+-]*)$")


def vendored_root_name(directory: Path) -> str:
    """*directory*'s name without a trailing ``-<version>`` suffix."""
    match = _VERSIONED_DIR.match(directory.name)
    return match.group("name") if match else directory.name


def _is_namespaced(directory: Path) -> bool:
    entries = list(directory.iterdir())
    return bool(entries) and all(e.is_dir() for e in entries)


def vendored_child_roots(include_root: Path) -> list[Path]:
    """The versioned, namespaced child directories of *include_root*, sorted.

    Empty when *include_root* is not a directory or cannot be listed.
    """
    try:
        children = sorted(include_root.iterdir())
    except OSError:
        return []
    found: list[Path] = []
    for child in children:
        if not child.is_dir() or not _VERSIONED_DIR.match(child.name):
            continue
        try:
            if _is_namespaced(child):
                found.append(child)
        except OSError:
            continue
    return found


def vendored_roots_under(
    roots: Sequence[Path], root_names: Collection[str]
) -> list[Path]:
    """:func:`vendored_child_roots` of every *roots* entry whose name (case
    folded) is in *root_names*, in *roots* order."""
    return [
        child
        for root in roots
        if root.name.lower() in root_names
        for child in vendored_child_roots(root)
    ]


def with_vendored_roots(
    search_dirs: Sequence[Path | str] | None,
    *public_inputs: Sequence[Path | str] | None,
) -> list[Path]:
    """*search_dirs* plus the vendored roots header parsing infers beside
    the ``include``/``inc`` ancestors of the *public_inputs* (``-H`` files
    and directories).

    Origin classification places a declaration by the roots it is given; a
    vendored root it is not given leaves the dependency's declarations
    looking like the library's own private headers. Handed over as search
    roots, they classify as compile context, the same as an explicit ``-I``
    of that root.
    """
    ancestors: dict[Path, None] = {}
    for group in public_inputs:
        for raw in group or ():
            path = Path(raw).resolve()
            ancestors.update(dict.fromkeys((path, *path.parents)))
    found = vendored_roots_under(list(ancestors), INCLUDE_ROOT_NAMES)
    given = [Path(d) for d in search_dirs or ()]
    seen = set(given)
    return [*given, *(p for p in dict.fromkeys(found) if p not in seen)]
