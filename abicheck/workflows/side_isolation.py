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

"""Resolve each side of a comparison in its own forked child process.

Why a process and not a thread: a header-AST dump allocates its parse tree
interleaved with the snapshot objects it builds, so when the tree is freed
the allocator's arenas stay pinned by the few snapshot objects inside each.
Measured on a 45-root oneDAL-style scan, 87% of the post-dump residency was
empty pymalloc pools (366 MiB live of 2.66 GiB resident), and neither
``gc.collect()``, ``malloc_trim`` nor ``PYTHONMALLOC=malloc`` returned it. A
child process that exits returns everything; only the finished snapshot
crosses back, pickled. Dumping each side in its own process measured a
-49.8% peak at unchanged wall time.

Selected by the ``low-memory`` performance profile
(:mod:`abicheck.model.performance`), never by this module. Linux-only: it
relies on ``fork`` so the side's resolution closure need not be picklable,
and ``fork`` is not a safe default on macOS or available on Windows. Where
:func:`isolation_supported` is false, :func:`run_isolated` runs the
callables in-process, exactly as before.

Children are forked from the calling thread before any result is read, so
two sides still resolve concurrently when the caller asked for that; the
parent receives each result, then reaps the child. A child that raises
sends its exception back (re-raised in the parent); one that dies without
answering -- killed by the OOM killer, say -- surfaces as a
:class:`~abicheck.errors.SnapshotError` naming its exit status.
"""

from __future__ import annotations

import gc
import mmap
import multiprocessing
import os
import pickle
import sys
import threading
import traceback
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any, TypeVar, cast

from ..errors import SnapshotError
from ..model.performance import ExecutionTuning

__all__ = [
    "beside",
    "concurrent_children_apply",
    "fork_child",
    "fork_is_safe",
    "isolation_supported",
    "reap_child",
    "resolve_cached_in_process",
    "run_cold_isolated",
    "run_isolated",
    "side_processes_enabled",
]

_T = TypeVar("_T")


def isolation_supported() -> bool:
    """Whether side resolution can run in forked children on this platform."""
    return sys.platform.startswith("linux")


def fork_is_safe() -> bool:
    """Whether this process may fork a worker child right now: the platform
    supports isolation and no other thread runs. Forking a multi-threaded
    process can leave a child waiting on a lock no thread of its own will
    ever release, so every fork in this package is gated on this."""
    return isolation_supported() and threading.active_count() == 1


def concurrent_children_apply(
    tuning: ExecutionTuning, old_fmt: str | None, new_fmt: str | None
) -> bool:
    """Whether two sides already cleared to resolve concurrently should do so
    in two concurrent children rather than two threads of this process.

    Only for two live binaries (*old_fmt*/*new_fmt* are their detected
    formats): extraction is dominated by Python under the GIL, so two
    threads barely overlap and two forked children do -- measured, a cold
    compare of two 60-module C++ libraries went from 64 s to 41 s. A stored
    snapshot, directory or package side keeps the thread path: loading one
    is cheap, and a child would pay to pickle its result back. So does a
    caller already running other threads (a typed-API host, a test runner):
    forking a multi-threaded process can leave a child waiting on a lock no
    thread of its own will ever release.
    """
    return (
        tuning.concurrent_side_processes
        and side_processes_enabled()
        and isolation_supported()
        and old_fmt is not None
        and new_fmt is not None
        and fork_is_safe()
    )


def side_processes_enabled() -> bool:
    """``ABICHECK_SIDE_PROCESSES`` (default on): ``0`` keeps both sides in
    this process -- for an embedding host that must not fork, or a test that
    observes side resolution in-process. *How* they then run is the caller's
    ``allow_parallel``: the typed API resolves them in two threads, the
    ``compare`` CLI (``allow_parallel=False``) one after the other."""
    from ..extract.env_flags import env_flag

    return env_flag("ABICHECK_SIDE_PROCESSES")


def _child(conn: Any, fn: Callable[[], Any]) -> None:
    try:
        payload: tuple[str, Any] = ("ok", fn())
    except BaseException as exc:  # noqa: BLE001 -- forwarded to the parent
        # A pickled exception loses its traceback, which is the only record
        # of where in the child it was raised; carry it as a note.
        exc.add_note(
            "Raised in the side-resolution child:\n"
            + "".join(traceback.format_exception(exc)).rstrip()
        )
        payload = ("err", exc)
    try:
        conn.send(payload)
    except (pickle.PicklingError, TypeError, AttributeError) as exc:
        # The result or the exception itself does not pickle: say so rather
        # than dying silently.
        conn.send(
            (
                "err",
                SnapshotError(f"side resolution result could not be returned: {exc!r}"),
            )
        )
    finally:
        conn.close()


def resolve_cached_in_process(fns: Sequence[Callable[[], _T]]) -> list[_T | None]:
    """Resolve each of *fns* here if the snapshot cache can serve it whole.

    ``None`` marks a side that would have to extract (a cache miss, or a
    dump shape the cache does not hold); only those are worth a child. A warm
    side measured ~12 s either way on oneDNN, but forked it cost 2.6x the
    peak memory and a third more CPU -- fork, pickle back, and a second
    resident copy, for a load that is cheap in-process. Any other failure
    propagates, exactly as it would have from the child.
    """
    from .cache_probe import CacheProbeMiss, cache_only_probe

    results: list[_T | None] = []
    for fn in fns:
        try:
            with cache_only_probe():
                results.append(fn())
        except CacheProbeMiss:
            results.append(None)
    return results


def run_cold_isolated(
    fns: Sequence[Callable[[], _T]],
    wrap: Callable[[Callable[[], _T]], Callable[[], _T]],
    *,
    concurrent: bool,
    may_wait: bool = False,
) -> list[_T]:
    """Resolve each of *fns*: a cache-served one here, the rest through
    :func:`run_isolated` (each wrapped by *wrap* first), results in order.

    Only *concurrent* (``balanced``) probes the cache first. Sequential
    isolation is the ``low-memory`` profile, whose contract is that no side's
    resolution -- a cache or stored-snapshot load included -- leaves its
    allocations in this process, so every side forks."""
    from ..deadline import check as check_deadline
    from .cache_probe import probed_miss_scope

    # The probe's misses ride into the children (fork copies the scope), so
    # a cold side does not look the same key up a second time.
    with probed_miss_scope():
        warm: list[_T | None] = (
            resolve_cached_in_process(fns) if concurrent else [None] * len(fns)
        )
        # The warm loads above ran outside any worker's deadline re-check.
        check_deadline()
        cold = [wrap(fn) for fn, res in zip(fns, warm, strict=True) if res is None]
        forked = iter(
            run_isolated(cold, concurrent=concurrent, may_wait=may_wait) if cold else []
        )
        return [res if res is not None else next(forked) for res in warm]


def run_isolated(
    fns: Sequence[Callable[[], _T]], *, concurrent: bool, may_wait: bool = False
) -> list[_T]:
    """Run each of *fns* and return their results in order.

    In forked children when :func:`isolation_supported`, else in-process. With
    *concurrent* the children all start before the first result is read;
    otherwise each finishes before the next starts, which bounds peak memory
    to one side at a time (the ``ABICHECK_PARALLEL_EXTRACTION=0`` contract).
    With *may_wait* (two sides that share no header input), the second one
    waits for the first when its AST shows both would not fit in memory.
    """
    if not isolation_supported():
        return [fn() for fn in fns]
    ctx = multiprocessing.get_context("fork")
    if not concurrent:
        return [_run_children(ctx, [fn])[0] for fn in fns]
    return _run_children(ctx, list(fns), may_wait)


def fork_child(
    ctx: Any, fn: Callable[[], Any], *, daemon: bool = True
) -> tuple[Any, Any]:
    """Fork one daemon child that runs *fn* and sends ``("ok", value)`` or
    ``("err", exc)`` back; return ``(process, receive end)``.

    The one fork primitive this package's process fan-outs share (the side
    children here, ``workflows.keyed_process_pool``'s release members).
    Everything the parent holds is moved into the permanent generation
    first, so a child's collections never traverse (and copy-on-write fault
    in) the inherited heap -- the fork-safety step the gc docs name. The
    caller reaps the child with :func:`reap_child`. *daemon* ``False`` is
    for a child that forks children of its own (``multiprocessing`` forbids
    a daemonic process to): such a caller must reap it on every path itself.
    """
    from ..storage.scratch_dir import process_scratch_dir

    # Made before the fork, so every child shares it: one child reads the AST
    # another left there, and a child's own directory would never be removed.
    process_scratch_dir()
    gc.freeze()
    try:
        recv, send = ctx.Pipe(duplex=False)
        proc = ctx.Process(target=_child, args=(send, fn), daemon=daemon)
        proc.start()
        send.close()
    finally:
        gc.unfreeze()
    return proc, recv


def _with_ast_sizes(fn: Callable[[], _T]) -> Callable[[], tuple[_T, int]]:
    """*fn*, also returning the header-AST bytes its dumps reported, so the
    parent can re-report them to an enclosing ``observe_ast_sizes`` sink (a
    release member's memory admission learns from them)."""
    from ..storage.ast_size_observer import observe_ast_sizes, sole_observer_scope

    def run() -> tuple[_T, int]:
        seen = [0]

        def _sink(nbytes: int) -> None:
            seen[0] += nbytes

        with observe_ast_sizes(_sink), sole_observer_scope():
            value = fn()
        return value, seen[0]

    return run


_SIDE_WAIT = "a side-resolution child process"


#: Peak resident bytes one side needs per byte of its stored AST document,
#: beyond the floor. SVS briefly holds 5% more than this gives as it ends, oneDAL
#: and oneMKL less than it gives; the uncommitted part of the memory covers that.
_PEAK_PER_AST_BYTE = 6.0
#: What a side holds that does not grow with its AST.
_SIDE_FLOOR_BYTES = 512 << 20
#: The part of the available memory two concurrent sides may plan for.
_COMMITTABLE = 0.85


def read_separate_headers(old: Sequence[Path], new: Sequence[Path]) -> bool:
    """Whether the two sides name header inputs, and no file is under both.

    Compared as the AST key spells them, resolved: a side that waits holds its
    parse lock, so a shared parse would leave each side waiting for the other.
    """
    sides = [{p.resolve() for p in side} for side in (old, new)]
    return all(sides) and not any(
        a.is_relative_to(b) or b.is_relative_to(a) for a in sides[0] for b in sides[1]
    )


def _telling_ast_size(fn: Callable[[], _T], first_ast: mmap.mmap) -> Callable[[], _T]:
    """*fn*, which leaves the size of its largest AST in *first_ast*."""
    from ..storage.ast_size_observer import ast_intake_gate

    def tell(nbytes: int) -> None:
        if nbytes > int.from_bytes(first_ast[:]):
            first_ast[:] = nbytes.to_bytes(len(first_ast))

    def run() -> _T:
        with ast_intake_gate(tell):
            return fn()

    return run


def _after_first_side(
    fn: Callable[[], _T], first_done: int, first_ast: mmap.mmap, committable: float
) -> Callable[[], _T]:
    """*fn*, which waits for the first side to end before building a tree
    that would not fit beside it.

    The AST's size is known only once the frontend has written it, so the two
    sides start together and the second decides here. Only the second ever
    waits, so the two cannot wait for each other. *first_done* is a pipe's
    read end that reports end of file when the first child exits. *first_ast*
    holds the first side's AST size; until it is known, the first side is
    taken to be as large as the second.
    """
    from ..storage.ast_size_observer import ast_intake_gate

    def gate(nbytes: int) -> None:
        both = nbytes + (int.from_bytes(first_ast[:]) or nbytes)
        if 2 * _SIDE_FLOOR_BYTES + _PEAK_PER_AST_BYTE * both <= committable:
            return
        import select

        from ..deadline import check as check_deadline

        while not select.select([first_done], [], [], 0.2)[0]:
            check_deadline()

    def run() -> _T:
        with ast_intake_gate(gate):
            return fn()

    return run


def _fork_sides(
    ctx: Any, fns: list[Callable[[], _T]], may_wait: bool
) -> list[tuple[Any, Any]]:
    from ..process_resources import available_mem_gib

    available = available_mem_gib() if may_wait and len(fns) == 2 else None
    if available is None:
        return [fork_child(ctx, _with_ast_sizes(fn)) for fn in fns]
    first_ast = mmap.mmap(-1, 8)  # anonymous and shared, so both children see it
    first_done, held_by_first = os.pipe()
    try:
        try:
            first = fork_child(
                ctx, _telling_ast_size(_with_ast_sizes(fns[0]), first_ast)
            )
        finally:
            os.close(held_by_first)
        committable = available * _COMMITTABLE * (1 << 30)
        second = _after_first_side(
            _with_ast_sizes(fns[1]), first_done, first_ast, committable
        )
        return [first, fork_child(ctx, second)]
    finally:
        os.close(first_done)
        first_ast.close()


def _run_children(
    ctx: Any, fns: list[Callable[[], _T]], may_wait: bool = False
) -> list[_T]:
    from ..storage.ast_size_observer import report_ast_size
    from .run_deadline import recv_bounded

    started = _fork_sides(ctx, fns, may_wait)
    results: list[_T] = []
    error: BaseException | None = None
    try:
        for proc, recv in started:
            if error is not None:
                break
            try:
                # Unpickling builds the whole snapshot graph at once; a gen-0
                # collection every few hundred allocations would rescan it
                # repeatedly for garbage it cannot contain yet.
                # Bounded by the run's deadline (2 h by default), the whole
                # frame included: a child that is alive but never answers, or
                # stops mid-frame, fails the run instead of hanging it; the
                # finally below terminates it.
                status, value = recv_bounded(recv, _SIDE_WAIT)
            except EOFError:
                # The child closed its end without answering. Bounded: it may
                # still be alive (SIGTERM-proof, deadlocked); the finally
                # below terminates and escalates whatever is left.
                proc.join(_TERMINATE_GRACE_SECONDS)
                status, value = "died", None
            except OSError as exc:
                # A partially written frame: the child died mid-transfer.
                status, value = (
                    "err",
                    SnapshotError(f"side resolution result transfer failed: {exc!r}"),
                )
            if status == "ok":
                value, ast_bytes = value
                report_ast_size(ast_bytes)
                results.append(value)
            elif status == "err":
                error = value
            else:
                error = SnapshotError(
                    f"side resolution process exited with status {proc.exitcode} "
                    "without returning a snapshot"
                )
    finally:
        # On failure a sibling's result is no longer wanted, and closing our
        # receive end cannot unblock its send: every later child inherited
        # that read end at fork. Terminate what is still running, then close
        # and reap everything -- on success and on any failure.
        abandoned = error is not None or len(results) != len(started)
        if abandoned:
            for proc, _recv in started:
                if proc.is_alive():
                    proc.terminate()
        for _proc, recv in started:
            recv.close()
        for proc, _recv in started:
            reap_child(proc, escalate=abandoned)
    if error is not None:
        raise error
    return results


@contextmanager
def beside(fn: Callable[[], _T], *, worth_it: bool) -> Iterator[Callable[[], _T]]:
    """Run *fn* in a forked child while the ``with`` body does other work.

    Yields a function that returns what *fn* returned, or raises what it
    raised. Without *worth_it*, or where this process may not fork a child
    (:func:`fork_is_safe`, a daemonic worker, ``ABICHECK_SIDE_PROCESSES=0``),
    *fn* runs here when that function is called. So it does when the child
    ended without an answer. *fn* must not matter for anything but its result.
    """
    from .run_deadline import recv_bounded

    if not (
        worth_it
        and side_processes_enabled()
        and fork_is_safe()
        and not multiprocessing.current_process().daemon
    ):
        yield fn
        return
    proc, recv = fork_child(multiprocessing.get_context("fork"), fn)
    answered = False

    def result() -> _T:
        nonlocal answered
        try:
            status, value = recv_bounded(recv, _SIDE_WAIT)
        except (EOFError, OSError):
            return fn()
        answered = True
        if status == "err":
            raise value
        return cast("_T", value)

    try:
        yield result
    finally:
        if not answered and proc.is_alive():
            proc.terminate()
        recv.close()
        reap_child(proc, escalate=not answered)


#: How long an abandoned child gets to act on SIGTERM before SIGKILL.
_TERMINATE_GRACE_SECONDS = 5.0


def reap_child(proc: Any, *, escalate: bool) -> None:  # noqa: ARG001 -- one bound for both paths; kept for callers
    """Join *proc* within the grace period; SIGKILL it if it outlives that.

    A forked child inherits the parent's signal dispositions, including the
    Python-level SIGTERM handler ``cli.main`` installs, and that handler can
    block on a lock the fork copied in its held state. SIGTERM is then a
    request the child cannot honour, and an unbounded ``join`` hangs the
    parent forever -- so no join here is unbounded, and a child still alive
    after the grace period is killed. *escalate* marks an abandoned child,
    whose caller has already sent SIGTERM; both paths now share the bound
    (a child whose result was read has nothing left to lose by the kill), so
    the flag is accepted for the callers' contract rather than acted on.
    """
    proc.join(_TERMINATE_GRACE_SECONDS)
    if proc.is_alive():
        proc.kill()
        proc.join(_TERMINATE_GRACE_SECONDS)
