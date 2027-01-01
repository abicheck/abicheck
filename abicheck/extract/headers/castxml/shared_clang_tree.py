# SPDX-License-Identifier: Apache-2.0
"""One clang tree for the joins of a CastXML dump.

The vector, variable-template and semantic joins each ask clang about the same
headers with the same options. Each used to acquire the tree for itself. The
first parse is shared by the caches below, but an acquisition still repeats
the compiler probes on the tree, and the one-shot memo leaves every third
reader to decode the stored document again: on SVS 48 s of a 390 s side.

A :class:`SharedClangTree` lives for one run of the joins. It keeps the first
successful acquisition and answers the later ones with it. A failed one is not
kept: the next join asks again, as it did before.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from ....storage.ast_handoff import current_ast_handoff
from ....storage.header_ast_cache import _ast_memo_slot
from ... import cache_dep_manifest

__all__ = ["SharedClangTree"]

_Dump = tuple[Any, str | None, bool]


class SharedClangTree:
    """See the module docstring. Every join must pass the same inputs."""

    def __init__(self) -> None:
        self._dump: _Dump | None = None
        self._inputs: tuple[Any, ...] | None = None
        self._deps: list[cache_dep_manifest.DepManifest | None] = []
        #: The cache keys the tree was stored under.
        self.stored_as: list[str] = []

    def acquire(
        self,
        clang_header_dump: Callable[..., _Dump],
        headers: list[Path],
        *args: Any,
        memoize: bool | None = None,
        **kwargs: Any,
    ) -> _Dump:
        """*clang_header_dump*'s answer, from the first join that got one.

        The dependencies of the parse are noted for every reader, so each
        join's own recording sees them."""
        inputs = (list(headers), args, kwargs)
        if self._dump is not None and self._inputs == inputs:
            for manifest in self._deps:
                cache_dep_manifest.note(manifest)
            return self._dump
        # The vector and variable-template joins can ask before the semantic
        # join. Let the graph publish its document before any of them looks
        # in the cache, or they can start a second clang on the same headers.
        if handoff := current_ast_handoff():
            handoff.wait_stored()
        stored_as: list[str] = []
        with cache_dep_manifest.recording() as recorded:
            dump = clang_header_dump(
                headers, *args, memoize=memoize, _surface_key_out=stored_as, **kwargs
            )
        self._deps = list(recorded.items or ())
        self._dump, self._inputs, self.stored_as = dump, inputs, stored_as
        return dump

    def drop(self) -> None:
        """Let the tree go: the last join has read it."""
        pending = _ast_memo_slot.value
        if self._dump and pending is not None and pending[2] is self._dump[0]:
            _ast_memo_slot.value = None  # memoized for a reader that had it
        self._dump = None
