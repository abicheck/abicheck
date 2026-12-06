"""Share one request's unparseable-header search between its parses.

A release's libraries usually share one header tree and one set of flags, so
every library repeats the same search for the headers that cannot compile
(:mod:`abicheck.extract.unparseable_header_fallback`): on oneDAL, ~290 of 610
headers, two minutes of castxml probes per library. The first search's
answer is kept here, keyed by everything a parse's outcome depends on, and a
sibling starts from it.

The answer is only a starting point. The sibling still runs the full parse
of the remaining headers, and a failure there falls back to its own search,
so a stale answer costs time, never a wrong surface. The key fingerprints
the listed headers, not every header they include, so the memo lives only
inside :func:`unparseable_header_scope` (one request), as the header graph's
bisection memo does.
"""

from __future__ import annotations

import threading
from collections.abc import Hashable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

from ..model.execution_cache import request_key
from ..model.execution_cache_scoped import ScopedCache

__all__ = [
    "UnparseableHeaderMemo",
    "current_unparseable_header_memo",
    "header_list_signature",
    "unparseable_header_scope",
]


class UnparseableHeaderMemo:
    """One request's search outcomes: key -> the headers it excluded."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._key_locks: dict[Hashable, threading.Lock] = {}
        self._outcomes: dict[Hashable, tuple[Path, ...]] = {}

    @contextmanager
    def slot(self, key: Hashable) -> Iterator[None]:
        """Serialize work on *key*, so a concurrent sibling waits for the
        first search instead of running its own."""
        with self._lock:
            key_lock = self._key_locks.setdefault(key, threading.Lock())
        with key_lock:
            yield

    def get(self, key: Hashable) -> tuple[Path, ...] | None:
        with self._lock:
            return self._outcomes.get(key)

    def put(self, key: Hashable, excluded: Sequence[Path]) -> None:
        with self._lock:
            self._outcomes[key] = tuple(excluded)


_SCOPE = ScopedCache("abicheck.extract.unparseable_header_memo")


def unparseable_header_scope() -> AbstractContextManager[None]:
    """Share unparseable-header searches across one request's parses."""
    return _SCOPE.scope()


def current_unparseable_header_memo() -> UnparseableHeaderMemo:
    """This request's memo; a throwaway one outside a scope, so a bare dump
    memoizes nothing."""
    return _SCOPE.get_or_compute(
        request_key(memo="unparseable_headers"), UnparseableHeaderMemo
    )


def header_list_signature(
    headers: Sequence[Path],
) -> tuple[tuple[str, int, int], ...]:
    """``(path, size, mtime_ns)`` per listed header, so an edited one misses."""
    sig: list[tuple[str, int, int]] = []
    for h in headers:
        try:
            st = Path(h).stat()
            sig.append((str(h), st.st_size, st.st_mtime_ns))
        except OSError:
            sig.append((str(h), -1, -1))
    return tuple(sig)
