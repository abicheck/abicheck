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

"""One temp directory per process for multi-gigabyte frontend output.

A run killed by SIGKILL (the OOM killer, a CI timeout) executes no
``finally``, so its AST dumps stayed in the temp directory for good. Each
process holds a lock on its directory's ``lock`` file; the kernel drops it
however the process ends, and the next process removes every directory whose
lock it can take. A lock, unlike a recorded pid, also answers correctly for
an owner in another container and for a reused pid. Without ``fcntl``
(Windows) nothing is reaped.
"""

from __future__ import annotations

import atexit
import os
import shutil
import stat
import tempfile
import threading
import time
from pathlib import Path

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

__all__ = ["process_scratch_dir"]

_PREFIX = "abicheck-scratch-"
#: Between ``mkdtemp`` and the lock a directory looks dead; leave it alone.
_GRACE_SECONDS = 60.0

_LOCK = threading.Lock()
_STATE: dict[str, tuple[Path, int]] = {}


def process_scratch_dir() -> Path:
    """This process's scratch directory, created (and the dead ones reaped)
    on first use per temp root. A forked child shares its parent's directory
    and, through the inherited descriptor, its lock; one that made its own
    would leave it behind, as ``os._exit`` runs no exit handler. So a parent
    calls this before it forks."""
    root = tempfile.gettempdir()
    with _LOCK:
        held = _STATE.get(root)
        if held is not None and held[0].is_dir():
            return held[0]
        _reap(Path(root))
        path = Path(tempfile.mkdtemp(prefix=_PREFIX, dir=root))
        fd = os.open(path / "lock", os.O_RDWR | os.O_CREAT, 0o600)
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        _STATE[root] = (path, fd)
        atexit.register(_release, os.getpid(), path, fd)
        return path


def _release(owner: int, path: Path, fd: int) -> None:
    if os.getpid() == owner:
        os.close(fd)  # Windows deletes no file that is open
        shutil.rmtree(path, ignore_errors=True)


def _reap(root: Path) -> None:
    if fcntl is None:
        return
    for path in root.glob(f"{_PREFIX}*"):
        try:
            info = path.lstat()
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.getuid()
                or time.time() - info.st_mtime < _GRACE_SECONDS
            ):
                continue
            fd = os.open(path / "lock", os.O_RDWR | os.O_NOFOLLOW)
        except OSError:
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass  # its owner is alive
        finally:
            os.close(fd)
