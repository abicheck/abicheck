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

"""Layout conventions of an unpacked binary release tarball."""

from __future__ import annotations

from pathlib import Path

from ..header_utils import iter_directory_headers


def find_tar_include_root(root: Path) -> Path | None:
    """The ``include/`` search root of an unpacked binary tarball, or ``None``.

    A release tarball ships its headers as ``include/`` either at the archive
    root or under one top-level ``<name>-<version>/`` directory. That
    directory is the ``#include`` search root (``-I``), so a public header's
    own ``#include "pkg/sub/x.h"`` resolves. Anything less regular (several
    top-level directories, no ``include/``, a ``usr/`` prefix) yields ``None`` -- the archive is
    then compared exactly as before, binary-only unless headers are given.
    """
    if not root.is_dir():
        return None
    candidates = [root / "include"]
    tops = [
        p
        for p in root.iterdir()
        if not p.name.startswith(".") and p.is_dir() and not p.is_symlink()
    ]
    # `usr/` is an install prefix (a devel-package layout), not a wrapper:
    # `discover_include_roots` already owns `usr/include` and its children.
    if len(tops) == 1 and tops[0].name != "usr":
        candidates.append(tops[0] / "include")
    for candidate in candidates:
        # An include/ with no recognised header (only a README, say) is no
        # header tree: adding it would make the -H expansion reject the run.
        if (
            candidate.is_dir()
            and not candidate.is_symlink()
            and iter_directory_headers(candidate)
        ):
            return candidate
    return None


__all__ = ["find_tar_include_root"]
