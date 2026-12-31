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

CastXML can also find that the headers name specializations it must complete.
The join then wants clang's document with the same ones complete, so the one
clang is writing would be read by nobody. :meth:`AstHandoff.completing` stops
that run, and :meth:`AstHandoff.completed` starts it again with the names, as
soon as they are known (:func:`run_beside_castxml`). On SVS that is one clang
run and one compaction of a 10 GB document less for each side.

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

from ..deadline import (
    CancelToken,
    ProcessCancelled,
    cancel_scope,
    check as check_deadline,
    current_cancel_token,
)
from .ast_cache_location import ast_cache_store
from .derived_ast import DerivedAstArtifact

__all__ = [
    "DEFERRED",
    "AstHandoff",
    "ast_handoff_scope",
    "current_ast_handoff",
    "run_beside_castxml",
]

#: What the graph's projector answers when it will read the document later.
DEFERRED = object()

#: How often a wait looks at the request's deadline and its cancellation.
_POLL_S = 0.1


class _Completion:
    """The names CastXML completes in one header set, once *known* is set."""

    def __init__(self, headers: Sequence[Path]) -> None:
        self.headers = list(headers)
        self.names: Any = None
        self.known = threading.Event()


class AstHandoff:
    """See the module docstring."""

    def __init__(self) -> None:
        self._project: Callable[[Path, Any], None] | None = None
        self._stored = threading.Event()
        self._finished = threading.Event()
        self._deferred = False
        self._entry: Path | None = None
        self._lock = threading.Lock()
        self._completion: _Completion | None = None
        self._running: tuple[list[Path], CancelToken] | None = None

    def completing(self, headers: Sequence[Path]) -> None:
        """CastXML is about to complete specializations that *headers* name."""
        with self._lock:
            if self._completion is None:
                self._completion = _Completion(headers)
                if self._running and self._running[0] == self._completion.headers:
                    self._running[1].cancel()

    def completed(self, names: Any = None) -> None:
        """*names* is what clang should complete, ``None`` for nothing known."""
        with self._lock:
            completion = self._completion
            if completion is not None and not completion.known.is_set():
                completion.names = names
                completion.known.set()

    def run_clang(self, headers: Sequence[Path], run: Callable[[Any], Any]) -> Any:
        """``run(names)`` for *headers*, where *names* is ``None`` unless
        CastXML completes some in the same headers."""
        token = CancelToken(current_cancel_token())
        with self._lock:
            completion = self._completion
            if completion is None:
                self._running = (list(headers), token)
        if completion is None:
            try:
                with cancel_scope(token):
                    return run(None)
            except ProcessCancelled:
                outer = current_cancel_token()
                if outer is not None and outer.cancelled:
                    raise
            finally:
                with self._lock:
                    self._running, completion = None, self._completion
        if completion is None or completion.headers != list(headers):
            return run(None)
        self._wait(completion.known)
        return run(completion.names)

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
            token = current_cancel_token()
            if token is not None and token.cancelled:
                raise ProcessCancelled()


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


def run_beside_castxml(
    handoff: AstHandoff | None, headers: Sequence[Path], run: Callable[[Any], Any]
) -> Any:
    """:meth:`AstHandoff.run_clang`, or a plain run where nothing runs beside it."""
    return run(None) if handoff is None else handoff.run_clang(headers, run)
