# SPDX-License-Identifier: Apache-2.0
"""Write a snapshot-cache entry in a forked child while the caller goes on.

A cold ``abicheck dump`` serializes its snapshot twice: once into the cache
entry, once into the user's output file. The two documents cannot share one
encode. The cache entry must hold the snapshot *as extracted*, and the caller
changes it afterwards (provenance stamps, build-info and source merges), while
the model's records are mutable, so no cheap check proves a section unchanged.
On ``libclang-cpp.so.18.1`` each encode takes about 3 s of a 12 s dump.

Under :func:`background_stores`, a store forks instead: the child holds a
copy-on-write image of the process taken at that instant, so the entry it
writes is the snapshot exactly as it stood, whatever the parent does next.
The two encodes then overlap instead of adding up. Forking happens only where
it is safe: Linux (macOS system libraries refuse to run after a fork), the
main thread the only one alive (a fork copies no other thread, and a lock one
of them held would stay locked in the child), and outside the shared matrix
cache, whose cross-process producer lock is held only for the store's
duration. Anywhere else, the store runs inline as before.

The scope waits for its children before it returns, and a lookup in the same
process waits for every pending store first, so no reader in this process
misses an entry that is still being written. A child that fails leaves no
entry: the cache is an optimization, and the write is atomic.
"""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from ....extract.env_flags import env_flag

__all__ = [
    "BACKGROUND_ENV",
    "background_enabled",
    "background_stores",
    "run_store",
    "wait_for_pending_stores",
]

_logger = logging.getLogger("abicheck.cache")

#: ``0`` turns background stores off, e.g. to profile one process.
BACKGROUND_ENV = "ABICHECK_BACKGROUND_CACHE_WRITE"

_ENABLED: ContextVar[bool] = ContextVar("abicheck_background_stores", default=False)
_PENDING: list[int] = []
_LOCK = threading.Lock()


def background_enabled() -> bool:
    """Whether :data:`BACKGROUND_ENV` leaves background stores on."""
    return env_flag(BACKGROUND_ENV)


def _can_fork() -> bool:
    return (
        _ENABLED.get()
        and sys.platform.startswith("linux")
        and hasattr(os, "fork")
        and threading.active_count() == 1
        and background_enabled()
        and not os.environ.get("ABICHECK_TEMPORARY_SNAPSHOT_DIR")
    )


def run_store(write: Callable[[], None]) -> None:
    """Run *write* -- a cache-entry store that never raises -- in a forked
    child when this scope allows it, else here and now."""
    if not _can_fork():
        write()
        return
    try:
        pid = os.fork()
    except OSError:
        _logger.debug("Cache store: fork failed, writing inline", exc_info=True)
        write()
        return
    if pid == 0:  # pragma: no cover - runs in the child, which never returns
        status = 1
        try:
            write()
            status = 0
        finally:
            # No atexit handlers, no stdio flush: the parent owns both.
            os._exit(status)
    with _LOCK:
        _PENDING.append(pid)


def wait_for_pending_stores() -> None:
    """Block until every store this process forked has finished."""
    while True:
        with _LOCK:
            if not _PENDING:
                return
            pid = _PENDING.pop()
        try:
            _, status = os.waitpid(pid, 0)
        except ChildProcessError:
            continue
        if status:
            _logger.debug("Cache store in child %d failed (status %d)", pid, status)


@contextmanager
def background_stores() -> Iterator[None]:
    """Let cache stores inside the block run in forked children; wait for
    all of them before leaving."""
    token = _ENABLED.set(True)
    try:
        yield
    finally:
        _ENABLED.reset(token)
        wait_for_pending_stores()
