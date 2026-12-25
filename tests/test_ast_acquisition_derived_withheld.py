# SPDX-License-Identifier: Apache-2.0
"""A derived-AST substitution answers its own consumer, never a sibling's.

Regression for ``compare`` crashing with ``AttributeError: 'object' object
has no attribute 'get'`` inside a forked side-resolution child. The
header-graph prefetch thread and the primary castxml dump's vector-spelling
join both acquire the same clang AST key in one request. When the prefetch
led, its ``derived_ast_scope`` took a stored projection instead of the tree,
the producer returned the private superseded marker in place of the AST, and
the request's acquisition table published that marker -- to a concurrent
waiter and to every later caller of the key. The vector join, which needs the
tree, then walked a bare ``object()``.

The class: whatever a producer returns because of its *caller's* context is
not a tree, so a consumer the table serves it to must not read it as one.
The answer still stays in the table, because every other derived consumer of
the key (each release member's header-graph attach) can take its own form
from the cache entry, and the key keeps one producer run. A consumer that
needs the tree replaces the answer with the tree. Exercised over every order
the consumers can meet in (derived first then tree, tree first then derived,
a tree consumer waiting on a derived leader, several derived consumers before
and after a tree consumer), each in this process and in a forked side child.
The oracle is the tree a scope-free producer builds.
"""

from __future__ import annotations

import shutil
import sys
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import ExitStack, contextmanager
from contextvars import copy_context
from pathlib import Path
from typing import Any

import pytest

from abicheck.extract.headers.clang.backend import clang_header_dump
from abicheck.storage.derived_ast import (
    DerivedAstArtifact,
    derived_ast_scope,
    offer_derived_ast_source,
)
from abicheck.storage.header_ast_cache import (
    ast_acquisition_scope,
    run_ast_acquisition_offering_entry,
)
from abicheck.workflows.side_isolation import run_isolated

_TREE = {"kind": "TranslationUnitDecl", "inner": [{"kind": "TypedefDecl"}]}
_PROJECTION = "stored-projection"

Acquired = tuple[Any, str, bool]


def _clang_like_producer(entry: Path, runs: list[str]) -> Callable[[], Acquired]:
    """What ``clang_header_dump``'s coordinated re-entry does: offer the cache
    entry to an open derived scope (``load_cached_ast``) and return the marker
    the offer hands back, or else the decoded tree."""

    def produce() -> Acquired:
        runs.append("produced")
        superseded = offer_derived_ast_source(entry, is_cache_entry=True)
        root = superseded if superseded is not None else dict(_TREE)
        return root, "ctx", False

    return produce


def _loader(path: Path, *, tree_in_hand: bool = False) -> str:
    """A final consumer with a stored projection: it takes the offer whether
    or not a tree is already in hand (a sidecar beats projecting one)."""
    return _PROJECTION


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("clang++") is None, reason="requires clang++")
@pytest.mark.parametrize("warm", [False, True], ids=["fresh", "cached"])
def test_cpp_projection_bypasses_ast_probes(tmp_path: Path, warm: bool) -> None:
    header = tmp_path / "api.hpp"
    header.write_text("template<class T> struct value { T x; };\n")
    if warm:
        clang_header_dump([header], [], "clang++", lang="c++", memoize=False)

    offers: list[Path] = []

    def load_existing(path: Path, *, tree_in_hand: bool) -> str | None:
        if not path.is_file():
            return None
        offers.append(path)
        return _loader(path, tree_in_hand=tree_in_hand)

    with derived_ast_scope(load_existing) as artifact:
        clang_header_dump([header], [], "clang++", lang="c++", memoize=False)

    assert (artifact.used, artifact.value) == (True, _PROJECTION)
    assert artifact.cache_path is not None and artifact.cache_path.is_file()
    (offered,) = offers
    assert (offered == artifact.cache_path) is warm
    cached, _, _ = clang_header_dump([header], [], "clang++", lang="c++", memoize=False)
    assert cached["kind"] == "TranslationUnitDecl"
    assert any(node.get("name") == "value" for node in cached["inner"])


def _derived(entry: Path, runs: list[str]) -> tuple[Acquired, DerivedAstArtifact]:
    with derived_ast_scope(_loader) as art:
        got = run_ast_acquisition_offering_entry(
            "clang", "k", entry, _clang_like_producer(entry, runs)
        )
    return got, art


def _tree_consumer(entry: Path, runs: list[str]) -> Acquired:
    return run_ast_acquisition_offering_entry(
        "clang", "k", entry, _clang_like_producer(entry, runs)
    )


def _sequential(entry: Path, derived_first: bool) -> dict[str, Any]:
    runs: list[str] = []
    with ast_acquisition_scope():
        if derived_first:
            (_marker, *_), art = _derived(entry, runs)
            tree = _tree_consumer(entry, runs)
            again = _tree_consumer(entry, runs)
        else:
            tree = _tree_consumer(entry, runs)
            (_marker, *_), art = _derived(entry, runs)
            again = _tree_consumer(entry, runs)
    return {
        "tree": tree[0],
        "again": again[0],
        "again_is_tree": again[0] is tree[0],
        "derived": (art.used, art.value),
        "runs": len(runs),
    }


def _tree_waits_on_derived_leader(entry: Path) -> dict[str, Any]:
    """The field shape: the derived consumer leads (the prefetch thread), the
    tree consumer arrives while it is still producing and waits on it."""
    runs: list[str] = []
    leading = threading.Event()
    release = threading.Event()
    inner = _clang_like_producer(entry, runs)

    def slow_leader() -> Acquired:
        leading.set()
        assert release.wait(10)
        return inner()

    out: dict[str, Any] = {}

    def lead() -> None:
        with derived_ast_scope(_loader) as art:
            run_ast_acquisition_offering_entry("clang", "k", entry, slow_leader)
        out["derived"] = (art.used, art.value)

    def follow() -> None:
        out["tree"] = _tree_consumer(entry, runs)[0]

    # Observe the follower blocking on the leader's future, so the leader
    # settles only once the waiter path -- not a later lookup -- is the one
    # under test.
    waiting = threading.Event()
    original_result = Future.result

    def observed_result(self: Future[Any], timeout: float | None = None) -> Any:
        waiting.set()
        return original_result(self, timeout)

    Future.result = observed_result  # type: ignore[method-assign]
    try:
        with ast_acquisition_scope():
            leader = threading.Thread(target=copy_context().run, args=(lead,))
            leader.start()
            assert leading.wait(10)
            follower = threading.Thread(target=copy_context().run, args=(follow,))
            follower.start()
            assert waiting.wait(10)
            release.set()
            leader.join(10)
            follower.join(10)
    finally:
        Future.result = original_result  # type: ignore[method-assign]
    out["runs"] = len(runs)
    return out


@pytest.fixture
def entry(tmp_path: Path) -> Path:
    path = tmp_path / "entry.json"
    path.write_text("{}")
    return path


def _in(where: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    if where == "forked-child":
        if not sys.platform.startswith("linux"):
            pytest.skip("side isolation forks; Linux only")
        (result,) = run_isolated([fn], concurrent=False)
        return result
    return fn()


@pytest.mark.parametrize("where", ["in-process", "forked-child"])
@pytest.mark.parametrize("derived_first", [True, False])
def test_tree_consumer_never_receives_the_derived_marker(
    where: str, derived_first: bool, entry: Path
) -> None:
    got = _in(where, lambda: _sequential(entry, derived_first))
    assert got["tree"] == _TREE and got["again"] == _TREE
    # The derived consumer still took the cheap form: the fix keeps the
    # marker from the others rather than giving up the substitution.
    assert got["derived"] == (True, _PROJECTION)
    # Derived first: the tree consumer replaced the derived answer with one
    # produce, and the third call reused that tree. Tree first: one produce
    # serves all three, the derived consumer substituting only its own copy.
    assert got["again_is_tree"]
    assert got["runs"] == (2 if derived_first else 1)


@pytest.mark.parametrize("where", ["in-process", "forked-child"])
def test_waiter_on_a_derived_leader_reacquires_a_real_tree(
    where: str, entry: Path
) -> None:
    got = _in(where, lambda: _tree_waits_on_derived_leader(entry))
    assert got["tree"] == _TREE
    assert got["derived"] == (True, _PROJECTION)
    assert got["runs"] == 2


def _derived_consumers_around_a_tree_consumer(entry: Path) -> dict[str, Any]:
    """Three derived consumers, a tree consumer, then a fourth derived one:
    a release's members, each with its header-graph attach, beside one
    castxml vector join."""
    runs: list[str] = []

    def derived_outcome() -> tuple[bool, Any]:
        art = _derived(entry, runs)[1]
        return art.used, art.value

    with ast_acquisition_scope():
        derived = [derived_outcome() for _ in range(3)]
        tree = _tree_consumer(entry, runs)
        derived.append(derived_outcome())
    return {"derived": derived, "tree": tree[0], "runs": len(runs)}


@pytest.mark.parametrize("where", ["in-process", "forked-child"])
def test_derived_consumers_share_one_acquisition_and_a_tree_replaces_it(
    where: str, entry: Path
) -> None:
    got = _in(where, lambda: _derived_consumers_around_a_tree_consumer(entry))
    assert got["derived"] == [(True, _PROJECTION)] * 4
    assert got["tree"] == _TREE
    # One produce for the first derived consumer, whose answer the next two
    # reuse; one for the tree consumer. A placeholder withdrawn from the table
    # instead re-ran the producer for every derived consumer (one per member).
    assert got["runs"] == 2


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="forks")
def test_child_failure_carries_the_childs_traceback() -> None:
    """The forwarded exception names where in the child it was raised; a
    pickled exception alone keeps only its message."""

    def deep_in_the_child() -> None:
        {}["missing"]  # noqa: B018 -- the failure under test

    with pytest.raises(KeyError) as info:
        run_isolated([deep_in_the_child], concurrent=False)
    notes = "\n".join(getattr(info.value, "__notes__", []))
    assert "Raised in the side-resolution child" in notes
    assert "deep_in_the_child" in notes


def test_failed_producer_keeps_its_traceback_for_the_leader() -> None:
    """The table strips the frames it hands to waiters, but the producer's own
    caller must still see where the producer failed."""

    def failing_producer() -> Acquired:
        raise ValueError("castxml exploded")

    with ast_acquisition_scope():
        with pytest.raises(ValueError) as info:
            run_ast_acquisition_offering_entry(
                "clang", "k", Path("/nonexistent"), failing_producer
            )
    frames = [f.name for f in info.traceback]
    assert "failing_producer" in frames


def test_tree_consumer_replaces_the_answer_when_no_entry_was_written(
    tmp_path: Path,
) -> None:
    """A derived answer whose cache entry was never written (inputs changed
    mid-acquisition) cannot be re-offered, so even the tree consumer's
    lookup must not stop at it: it produces the tree in its place."""
    missing = tmp_path / "never-written.json"
    runs: list[str] = []
    with ast_acquisition_scope():
        (_marker, *_), art = _derived(missing, runs)
        tree = _tree_consumer(missing, runs)
    assert (art.used, art.value) == (True, _PROJECTION)
    assert tree[0] == _TREE
    assert len(runs) == 2


@pytest.mark.parametrize("held", ["missing", "replaced", "in-flight", "failed"])
def test_discard_result_drops_only_the_exact_completed_value(held: str) -> None:
    from abicheck.storage.header_ast_cache import AstAcquisitionScope

    scope = AstAcquisitionScope()
    stale = object()
    lookup = ("clang", "k")
    future: Future[Any] = Future()
    if held == "replaced":
        future.set_result(object())
    elif held == "failed":
        future.set_exception(RuntimeError("producer failed"))
    if held != "missing":
        scope._entries[lookup] = future
    scope.discard_result("clang", "k", stale)
    # Nothing but the exact completed value is ever dropped: a waiter may be
    # blocked on the in-flight future, and a replacement is someone's tree.
    assert scope._entries.get(lookup) is (None if held == "missing" else future)

    exact: Future[Any] = Future()
    exact.set_result(stale)
    scope._entries[lookup] = exact
    scope.discard_result("clang", "k", stale)
    assert lookup not in scope._entries


@pytest.mark.parametrize("stored", [None, _PROJECTION], ids=["absent", "stored"])
def test_a_declined_offer_gives_its_lock_back_before_the_ast_is_acquired(
    entry: Path, stored: str | None
) -> None:
    """The loader locks its derived form. Kept through the acquisition of the
    AST, that lock closes a wait cycle with a process that holds the AST's."""
    held: list[str] = []
    held_while_producing: list[list[str]] = []

    @contextmanager
    def lock() -> Iterator[None]:
        held.append("projection")
        try:
            yield
        finally:
            held.remove("projection")

    def produce() -> Acquired:
        held_while_producing.append(list(held))
        return dict(_TREE), "ctx", False

    with ast_acquisition_scope():
        _derived(entry, [])  # the table now holds another consumer's answer
        with ExitStack() as locks:

            def load(_path: Path, *, tree_in_hand: bool = False) -> str | None:
                if not tree_in_hand:
                    art.lock = locks
                    locks.enter_context(lock())
                return stored

            with derived_ast_scope(load) as art:
                got = run_ast_acquisition_offering_entry("clang", "k", entry, produce)
            if stored is None:
                assert held_while_producing == [[]]
                assert (got[0], held, art.lock) == (_TREE, [], None)
            else:
                # Taken: nothing is acquired, and the lock stays with its owner.
                assert held_while_producing == []
                assert (art.value, held) == (stored, ["projection"])
        assert held == []
