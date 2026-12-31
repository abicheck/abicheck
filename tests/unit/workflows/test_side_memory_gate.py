# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The second side of a cold compare waits when both trees would not fit."""

from __future__ import annotations

import multiprocessing
import sys
import time
from pathlib import Path

import pytest

from abicheck import process_resources
from abicheck.storage.ast_size_observer import mark_ast_intake, sole_observer
from abicheck.workflows import side_isolation
from abicheck.workflows.side_isolation import read_separate_headers

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"), reason="forks one child per side"
)

_GIB = 1 << 30


def _side(ast_bytes: int, hold: float) -> tuple[float, float]:
    """When this side was admitted to build its tree, and when it let go of it."""
    mark_ast_intake("ast.intake:start", ast_bytes, backend="clang")
    admitted = time.monotonic()
    time.sleep(hold)
    return admitted, time.monotonic()


def _run(
    monkeypatch: pytest.MonkeyPatch,
    sizes: tuple[int, int],
    gib: float | None,
    wait: bool,
) -> list[tuple[float, float]]:
    monkeypatch.setattr(side_isolation, "isolation_supported", lambda: True)
    monkeypatch.setattr(process_resources, "available_mem_gib", lambda: gib)
    return side_isolation.run_isolated(
        [lambda: _side(sizes[0], 0.6), lambda: _side(sizes[1], 0.0)],
        concurrent=True,
        may_wait=wait,
    )


@pytest.mark.parametrize("size", [_GIB // 4, _GIB, 4 * _GIB])
def test_trees_that_do_not_fit_together_are_built_in_turn(
    monkeypatch: pytest.MonkeyPatch, size: int
) -> None:
    first, second = _run(monkeypatch, (size, size), 4.0, True)
    assert second[0] >= first[1]


@pytest.mark.parametrize(
    ("size", "gib", "wait"),
    [
        (1 << 20, 4.0, True),  # both fit
        (786_080_951, 13.0, True),  # Intel SVS on a 16 GB machine
        (_GIB, 4.0, False),  # both sides read one header set
        (_GIB, None, True),  # the host does not say what is available
    ],
)
def test_otherwise_the_sides_overlap(
    monkeypatch: pytest.MonkeyPatch, size: int, gib: float | None, wait: bool
) -> None:
    monkeypatch.setattr(side_isolation, "isolation_supported", lambda: True)
    monkeypatch.setattr(process_resources, "available_mem_gib", lambda: gib)
    second_admitted = multiprocessing.get_context("fork").Event()

    def first() -> bool:
        mark_ast_intake("ast.intake:start", size, backend="clang")
        return second_admitted.wait(30)

    def second() -> None:
        mark_ast_intake("ast.intake:start", size, backend="clang")
        second_admitted.set()

    seen = side_isolation.run_isolated([first, second], concurrent=True, may_wait=wait)
    assert seen[0], "the second side was held until the first ended"


@pytest.mark.parametrize(
    ("first", "second", "gib", "waits"),
    [
        (5 * _GIB // 4, 786_080_951, 13.0, True),  # the second alone would fit twice
        (_GIB // 8, _GIB, 10.0, False),  # twice the second would not fit
        (_GIB, _GIB // 8, 10.0, False),
        (_GIB, _GIB, 10.0, True),
    ],
)
def test_the_second_side_counts_the_first_sides_own_tree(
    monkeypatch: pytest.MonkeyPatch, first: int, second: int, gib: float, waits: bool
) -> None:
    monkeypatch.setattr(side_isolation, "isolation_supported", lambda: True)
    monkeypatch.setattr(process_resources, "available_mem_gib", lambda: gib)
    fork = multiprocessing.get_context("fork")
    first_known, second_admitted = fork.Event(), fork.Event()

    def one() -> bool:
        mark_ast_intake("ast.intake:start", first, backend="clang")
        # A later, smaller document does not hide the largest one.
        mark_ast_intake("ast.intake:start", 1, backend="castxml")
        first_known.set()
        return second_admitted.wait(1.5 if waits else 30)

    def two() -> None:
        assert first_known.wait(30)
        mark_ast_intake("ast.intake:start", second, backend="clang")
        second_admitted.set()

    overlapped = side_isolation.run_isolated([one, two], concurrent=True, may_wait=True)
    assert overlapped[0] is not waits


def test_only_separate_header_sets_may_wait(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every spelling of a shared header keeps the sides from waiting."""
    monkeypatch.chdir(tmp_path)
    for name in ("old", "new"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "api.h").write_text("int f(void);\n")
    (tmp_path / "alias").symlink_to(tmp_path / "old")
    shared = [
        Path("old/api.h"),
        tmp_path / "old/api.h",
        Path("new/../old/api.h"),
        Path("alias/api.h"),
        Path("old"),
        tmp_path,
    ]
    for a in shared:
        for b in shared:
            assert not read_separate_headers([a], [Path("new/other.h"), b])
        if a != tmp_path:
            assert read_separate_headers([a], [Path("new/api.h")])
    # A side whose headers come from elsewhere (a manifest) names none here.
    assert not read_separate_headers([], [Path("new/api.h")])


def test_a_first_side_that_dies_does_not_hold_the_second(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def dies() -> None:
        raise ValueError("first side")

    monkeypatch.setattr(side_isolation, "isolation_supported", lambda: True)
    monkeypatch.setattr(process_resources, "available_mem_gib", lambda: 1.0)
    started = time.monotonic()
    with pytest.raises(ValueError, match="first side"):
        side_isolation.run_isolated(
            [dies, lambda: _side(_GIB, 0.0)], concurrent=True, may_wait=True
        )
    assert time.monotonic() - started < 10


def test_only_a_side_child_is_the_sole_observer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(side_isolation, "isolation_supported", lambda: True)
    assert side_isolation.run_isolated([sole_observer] * 2, concurrent=True) == [
        True,
        True,
    ]
    assert not sole_observer()
