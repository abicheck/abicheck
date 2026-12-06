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
    """Share unparseable-header searches across one request's parses.

    Also shares resolved quoted-include paths, which those searches' dialect
    scans walk once per bisected group.
    """
    return _joined_scope()


@contextmanager
def _joined_scope() -> Iterator[None]:
    from .quoted_include_expansion import include_resolution_scope

    with _SCOPE.scope(), include_resolution_scope():
        yield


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


def exports_correlating_with(
    exported_symbols: frozenset[str], declared_identifiers: frozenset[str]
) -> frozenset[str]:
    """The exports that alone would make
    :func:`~abicheck.extract.headers.ast_config._exported_symbols_indicate_cpp`
    say C++ for *declared_identifiers*.

    The same rule, one symbol at a time, in ``O(len(symbol))``: an Itanium
    name's source names are the length-prefixed runs that start a digit run
    (an identifier never starts with a digit, so a run is never split), an
    MSVC name's are each ``?`` up to the next ``@``. A non-ASCII symbol, where
    a character count is not the byte count the prefix holds, is checked by
    the original rule.
    """
    from .headers.ast_config import _exported_symbols_indicate_cpp

    if not declared_identifiers:
        return frozenset()
    found: set[str] = set()
    for sym in exported_symbols:
        if sym.startswith(("_Z", "__Z")):
            if not sym.isascii():
                if _exported_symbols_indicate_cpp(
                    frozenset({sym}), declared_identifiers
                ):
                    found.add(sym)
                continue
            i, n = 0, len(sym)
            while i < n:
                if sym[i].isdigit() and (i == 0 or not sym[i - 1].isdigit()):
                    j = i
                    while j < n and sym[j].isdigit():
                        j += 1
                    digits = sym[i:j]
                    # A run with more digits than the symbol has characters
                    # names no length in it (and could exceed int()'s limit).
                    size = int(digits) if len(digits) <= len(str(n)) else -1
                    if (
                        size >= 0
                        and str(size) == digits
                        and sym[j : j + size] in declared_identifiers
                    ):
                        found.add(sym)
                        break
                    i = j
                else:
                    i += 1
        elif sym.startswith("?"):
            k = sym.find("?")
            while k != -1:
                end = sym.find("@", k + 1)
                if end == -1:
                    break
                if sym[k + 1 : end] in declared_identifiers:
                    found.add(sym)
                    break
                k = sym.find("?", k + 1)
    return frozenset(found)
