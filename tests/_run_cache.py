# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Fixtures for what a run keeps on disk (ADR-100); ``conftest.py`` loads them."""

from __future__ import annotations

import itertools
import shutil
from collections.abc import Iterator

import pytest

_rmtree = shutil.rmtree  # a test may replace the function

_RUN_CACHES = itertools.count()


@pytest.fixture(autouse=True)
def _one_run_cache_per_test(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A run shares its parses through a directory of the process, and every
    test of a worker is in one process: without this a test could be answered
    from the parse of another."""
    from abicheck.storage import persistent_cache, scratch_dir

    name = f"test-{next(_RUN_CACHES)}"
    monkeypatch.setattr(
        persistent_cache,
        "process_scratch_dir",
        lambda: scratch_dir.process_scratch_dir() / name,
    )
    yield
    for root, _ in list(scratch_dir._STATE.values()):
        _rmtree(root / name, ignore_errors=True)


@pytest.fixture
def persistent_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the caches on disk after a run, as a user who opts in does.

    Off by default (ADR-100). A test of what a stored entry does asks for this
    with ``pytest.mark.usefixtures``; every other test runs the default.
    """
    monkeypatch.setenv("ABICHECK_PERSISTENT_CACHE", "1")
