# SPDX-License-Identifier: Apache-2.0
"""One clang AST for the two passes of a castxml dump that both need it.

A castxml dump asks clang about the same headers twice: the castxml backend
joins declaration facts from the AST, and the header graph is projected from
it. The two run on two threads, and each used to run clang, compact its output
and decode it for itself.

An :class:`AstHandoff` connects them. The graph's thread runs clang and stores
the document (:meth:`AstHandoff.hand_over`); the join waits for that
(:meth:`AstHandoff.wait_stored`), decodes the stored document, and shows the
tree to the graph's projector before dropping it (:meth:`AstHandoff.offer`).
The graph's thread then finds its projection stored beside the document.

Every step is optional. When the join does not run, reads another document, or
fails, the graph's thread reads the stored document itself once the dump it
runs beside is done (:meth:`AstHandoff.finish`).
"""

from __future__ import annotations

import contextvars
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from ..deadline import check as check_deadline
from .ast_cache_location import ast_cache_store
from .derived_ast import DerivedAstArtifact

__all__ = ["DEFERRED", "AstHandoff", "ast_handoff_scope", "current_ast_handoff"]

#: What the graph's projector answers when it will read the document later.
DEFERRED = object()

#: How often a wait looks at the request's deadline and its cancellation.
_POLL_S = 0.1


class AstHandoff:
    """See the module docstring."""

    def __init__(self) -> None:
        self._project: Callable[[Path, Any], None] | None = None
        self._stored = threading.Event()
        self._finished = threading.Event()
        self._deferred = False
        self._entry: Path | None = None

    def first_offer(self, document: Path) -> tuple[Any] | None:
        """The projector's answer to *document* while clang may still run.

        ``DEFERRED`` for a document that exists, once; ``None`` in the tuple
        for a cache entry still to be written. No tuple once a document was
        deferred: the projector then reads it. Nothing here takes the
        projection's lock, because the thread waits next, and the dump it
        waits for can need another dump that wants the same lock.
        """
        if self._deferred:
            return None
        self._deferred = document.is_file()
        return (DEFERRED if self._deferred else None,)

    def stored(self) -> None:
        """Stop waiting for the graph's clang: it has finished, or never will,
        or it is about to wait for another graph, whose dump can wait for ours."""
        self._stored.set()

    def hand_over(
        self,
        deferred: DerivedAstArtifact,
        project: Callable[[Path, Any], None],
        keys: Sequence[str] = (),
    ) -> None:
        """Leave the stored document to the join, wait for the dump, and clear
        *deferred* for the next read. *project* stores a tree's projection.

        *keys* names the cache entry the document was stored as, where known.
        It is not the first one that was looked up when C headers turned out to
        be C++, which the join knows from CastXML before it asks."""
        self._entry, self._project = deferred.cache_path, project
        for key in keys:
            self._entry = ast_cache_store(key, "clang").path(key)
        self.stored()
        self._wait(self._finished)
        deferred.value, deferred.used = None, False

    def wait_stored(self) -> None:
        self._wait(self._stored)

    def offer(self, entry: Path, tree: Any) -> None:
        """Show the *tree* decoded from *entry* to the graph's projector."""
        if self._project and entry == self._entry and not self._finished.is_set():
            self._project(entry, tree)
            self.finish()

    def finish(self) -> None:
        """No tree will be offered from now on."""
        self._finished.set()

    @staticmethod
    def _wait(event: threading.Event) -> None:
        while not event.wait(_POLL_S):
            check_deadline()


_handoff: contextvars.ContextVar[AstHandoff | None] = contextvars.ContextVar(
    "_ast_handoff", default=None
)


def current_ast_handoff() -> AstHandoff | None:
    return _handoff.get()


@contextmanager
def ast_handoff_scope(handoff: AstHandoff | None) -> Iterator[None]:
    token = _handoff.set(handoff)
    try:
        yield
    finally:
        _handoff.reset(token)
