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
"""Which directory trees a cache key may digest at all (ADR-062 D11).

A cache key folds every file under an include root or a ``--sysroot``. That is
sound and cheap for a project's headers. It is neither for the root of a running
system: ``/`` holds hundreds of thousands of files that change all the time, and
the kernel's virtual filesystems under it, whose "files" can block on read
(``/proc/<pid>/pagemap``), have no end (``/proc/kcore``) or act when opened.

Such a tree is reported as :data:`UNDIGESTED` rather than digested in part: a
partial digest would let an entry be served after a change in the part nobody
looked at. Every cache treats that marker as "do not store, do not serve", so
the dump runs live and stays correct.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

__all__ = ["MAX_TREE_FILES", "UNDIGESTED", "TreeTooLarge", "is_live_system_root"]

#: The digest of a tree that was not read. Not a hex digest, so it can never
#: equal one.
UNDIGESTED = "undigested-tree"

#: Listing a tree this large takes a second or two and hashing it far longer,
#: on every run. The largest header trees in use (a full ``/usr/include``, a
#: vendored Boost, a cross-compilation sysroot) are well below it.
MAX_TREE_FILES = 250_000

#: Filesystems whose content the kernel makes up on read.
_VIRTUAL_FILESYSTEMS = frozenset(
    "autofs binfmt_misc bpf cgroup cgroup2 configfs debugfs devpts devtmpfs "
    "efivarfs fusectl hugetlbfs mqueue nsfs proc pstore rpc_pipefs securityfs "
    "selinuxfs sysfs tracefs".split()
)

_OCTAL = re.compile(r"\\([0-7]{3})")


class TreeTooLarge(Exception):
    """A tree holds more than the caller's limit of files."""


def _virtual_mount_points() -> list[str]:
    """Where virtual filesystems are mounted now; ``[]`` where the platform
    does not say (only Linux has them)."""
    try:
        with open("/proc/self/mountinfo", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError:
        return []
    points = []
    for line in lines:
        mount, _, source = line.partition(" - ")
        fields, fstype = mount.split(), source.split()
        if len(fields) > 4 and fstype and fstype[0] in _VIRTUAL_FILESYSTEMS:
            points.append(_OCTAL.sub(lambda m: chr(int(m[1], 8)), fields[4]))
    return points


def is_live_system_root(root: Path | str) -> bool:
    """Whether *root* is the root of a running system, or part of its virtual
    filesystems: ``/`` or a drive root under any spelling, a chroot or
    container root with ``/proc`` mounted in it, ``/proc`` itself."""
    real = os.path.realpath(root)
    if os.path.dirname(real) == real:
        return True
    inside = real + os.sep
    return any(
        point == real or point.startswith(inside) or inside.startswith(point + os.sep)
        for point in _virtual_mount_points()
    )
