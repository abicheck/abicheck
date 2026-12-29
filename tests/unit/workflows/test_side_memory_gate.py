# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The second side of a cold compare waits when both trees would not fit."""

from __future__ import annotations

import sys
import time

import pytest

from abicheck import process_resources
from abicheck.storage.ast_size_observer import mark_ast_intake, sole_observer
from abicheck.workflows import side_isolation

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
        (_GIB, 4.0, False),  # both sides read one header set
        (_GIB, None, True),  # the host does not say what is available
    ],
)
def test_otherwise_the_sides_overlap(
    monkeypatch: pytest.MonkeyPatch, size: int, gib: float | None, wait: bool
) -> None:
    first, second = _run(monkeypatch, (size, size), gib, wait)
    assert second[0] < first[1]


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
