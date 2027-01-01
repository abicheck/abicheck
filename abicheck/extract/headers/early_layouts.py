# SPDX-License-Identifier: Apache-2.0
"""Measure the layouts behind macros while the rest of a dump goes on.

:func:`~.guarded_layouts.attach_guarded_layouts` runs the header compiler up to
nine times on a finished snapshot, and nothing else ran meanwhile: about 40 s of
a cold SVS compare. The questions are known once the headers are parsed. An
:class:`EarlyLayouts` asks them then, on a thread of its own, beside the header
graph and the passes that follow it.

It answers nothing itself. The final call asks for what the finished snapshot
needs and takes an early answer only to the same question under the same
command. Dependency scoping drops records after the parse, so the early call
asks about more of them.
"""

from __future__ import annotations

import contextvars
import dataclasses
import logging
from collections.abc import Iterator, Sequence
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from ...deadline import CancelToken, cancel_scope, current_cancel_token
from ...process_resources import BudgetedExecutor
from .guarded_layouts import KnownLayouts, attach_guarded_layouts
from .layout_prober import Replies

if TYPE_CHECKING:
    from ...compile_context import CompileContext
    from ...model import AbiSnapshot

__all__ = ["EarlyLayouts", "early_layouts_scope", "headers_parsed"]

log = logging.getLogger(__name__)

#: Records an early call asks about: those that scoping drops come on top.
_MOST_RECORDS = 1600


class EarlyLayouts:
    """See the module docstring. One per dump."""

    def __init__(
        self,
        headers: Sequence[Path],
        includes: Sequence[Path],
        compile_ctx: CompileContext | None,
    ) -> None:
        self._headers, self._includes = list(headers), list(includes)
        self._ctx = compile_ctx
        self._token = CancelToken(parent=current_cancel_token())
        self._pool: BudgetedExecutor | None = None
        self._job: Future[KnownLayouts] | None = None

    def start(self, snap: AbiSnapshot) -> None:
        """Ask for the layouts of *snap*, which the caller goes on to change."""
        if self._job is not None or not snap.from_headers or snap.conditional_fields:
            return
        self._pool = BudgetedExecutor(1, thread_name_prefix="abicheck-layouts")
        if not self._pool.granted_threads:
            return  # Inline, it would only be done twice.
        seen = dataclasses.replace(
            snap, types=list(snap.declarations.types), conditional_fields={}
        )
        try:
            self._job = self._pool.submit(
                contextvars.copy_context().run, self._ask, seen
            )
        except RuntimeError as exc:  # No more threads.
            log.debug("early layout probes did not start: %s", exc)

    def _ask(self, snap: AbiSnapshot) -> KnownLayouts:
        known = KnownLayouts()
        known.replies.most = _MOST_RECORDS
        with cancel_scope(self._token):
            attach_guarded_layouts(
                snap,
                self._headers,
                includes=self._includes,
                compile_ctx=self._ctx,
                known=known,
            )
        return known

    def known(self) -> KnownLayouts | None:
        """What was read and measured, ``None`` where nothing was."""
        if self._job is None:
            return None
        try:
            known = self._job.result()
        except Exception as exc:  # noqa: BLE001 -- the final call does it all then
            log.debug("early layout probes failed: %s", exc)
            return None
        known.replies.most = Replies().most
        return known

    def close(self) -> None:
        """Stop what still runs."""
        if self._pool is not None:
            self._token.cancel()
            self._pool.shutdown(wait=True)


_early: contextvars.ContextVar[EarlyLayouts | None] = contextvars.ContextVar(
    "_early_layouts", default=None
)


@contextmanager
def early_layouts_scope(early: EarlyLayouts | None) -> Iterator[None]:
    """Let the native dump inside this block start *early*."""
    token = _early.set(early)
    try:
        yield
    finally:
        _early.reset(token)


def headers_parsed(snap: AbiSnapshot) -> None:
    """The headers of the current dump are read into *snap*."""
    early = _early.get()
    if early is not None:
        early.start(snap)
