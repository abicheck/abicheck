# Copyright 2026 Nikolay Petrov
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

"""The export policy of one link command, shared by every build adapter.

A linker decides a library's exports from its version script (GNU/LLVM
``--version-script``), exported-symbols list (Apple ``ld``) or module-definition
file (MSVC ``/DEF``), and its identity from ``-soname``/``-install_name``. Each
build system spells the link command differently but passes the same flags, so
they are read in one place: an adapter that parsed its own link lines without
this left ``LinkUnit.version_script`` empty and the export-policy diff
(ADR-029 D9) blind.

The export map's *path* rarely changes when its contents do, so
:func:`export_map_digest` records what the file said at collection time.
"""

from __future__ import annotations

import hashlib
import os
import stat
from collections.abc import Iterable
from pathlib import Path

from ..build_evidence import LinkUnit

#: An export map is hand-written or generated text; a larger file is not one.
_MAX_EXPORT_MAP_BYTES = 4 * 1024 * 1024


def is_shared_link(argv: list[str], output: str) -> bool:
    """Whether a link command produces a shared library."""
    low = output.lower()
    return (
        low.endswith((".so", ".dylib", ".dll", ".pyd"))
        or ".so." in low
        or any(a in ("-shared", "-dynamiclib", "-bundle", "-G") for a in argv)
        or any(a.upper() in ("/DLL", "/LD", "/LDD", "-DLL") for a in argv)
    )


def export_map_digest(export_map: str, roots: Iterable[Path | str]) -> str:
    """Digest of *export_map*'s contents, or ``""`` when it cannot be read.

    A relative path is tried against each of *roots* in order (the link
    command's own directory first). Line endings and trailing blanks do not
    change what a linker reads, so they do not change the digest.
    """
    if not export_map:
        return ""
    spelled = Path(os.path.expanduser(export_map))
    candidates = (
        [spelled]
        if spelled.is_absolute()
        else [Path(os.path.expanduser(str(r))) / spelled for r in roots if str(r)]
    )
    for path in candidates:
        try:
            st = path.stat()
            if not stat.S_ISREG(st.st_mode) or st.st_size > _MAX_EXPORT_MAP_BYTES:
                continue
            data = path.read_bytes()
        except (OSError, ValueError):
            continue
        text = b"\n".join(line.rstrip() for line in data.splitlines()).strip()
        return f"sha256:{hashlib.sha256(text).hexdigest()}"
    return ""


def stamp_export_map_digests(
    link_units: Iterable[LinkUnit], roots: Iterable[Path | str] = ()
) -> None:
    """Record each link unit's export-map contents, where the file is readable."""
    extra = list(roots)
    for unit in link_units:
        if unit.version_script and not unit.export_map_digest:
            unit.export_map_digest = export_map_digest(
                unit.version_script, [unit.directory, *extra]
            )
