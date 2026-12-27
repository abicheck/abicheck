# SPDX-License-Identifier: Apache-2.0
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

"""Collect only the test files that can carry a marker (``--collect-mentioning``).

``-m slow`` over ``tests/`` keeps ~270 of ~64,000 tests, but pytest still
imports and collects every module first -- in each xdist worker. Measured on
a 4-core container that was ~87s per worker before a single slow test ran,
and roughly twice that on a GitHub runner: the largest fixed cost of the
``slow`` lane.

``--collect-mentioning=slow`` skips, at collection time, any test module whose
source text never contains ``slow``. A marker can only reach a test through
code naming it -- ``pytest.mark.slow``, ``pytestmark = ...slow``, or an alias
imported under a name containing it -- so the files kept are a superset of
those that can hold a ``slow`` test, and the ``-m`` expression still decides
which tests in them run.

An alias can hide the marker name (``heavy = pytest.mark.slow`` imported
elsewhere as ``heavy``), and its lane would then never see the module. Every
collection therefore fails on such a test (:func:`hidden`): the unit tests of a
pull request collect the module it adds, whichever lane it is for.

Filtering happens in ``pytest_ignore_collect`` during ordinary ``tests/``
collection rather than by passing a file list on the command line: an
explicit file list changes how some modules import (measured: one module
failed to import that way, dropping five slow tests).
"""

from __future__ import annotations

import ast
import os
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

OPTION = "--collect-mentioning"
#: The markers that ``scripts/verify.py`` passes to it.
MARKERS = frozenset(
    {"repo_scan", "integration", "abiforge_full", "libabigail", "abicc", "slow"}
)


def add_option(parser) -> None:
    parser.addoption(
        OPTION,
        default=None,
        metavar="TEXT",
        help=(
            "Skip collecting test modules whose source never contains TEXT "
            "(e.g. `-m slow --collect-mentioning=slow`); see tests/pytest_marker_prefilter.py."
        ),
    )


def share_trees(config) -> None:
    """A run that collects only ``repo_scan`` tests reads trees and nothing
    else, so it can share them; see ``scripts/shared_ast.py``. The trees of the
    repository take 2.3 GB in each worker, so not on a machine without it."""
    if config.getoption(OPTION) != "repo_scan":
        return
    from abicheck.process_resources import available_mem_gib

    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    if (available_mem_gib() or 0) / workers >= 3:
        from scripts import shared_ast

        shared_ast.install(collect=True)


def should_ignore(path: Path, text: str | None) -> bool:
    """True when *path* is a test module that cannot mention *text*.

    Only ``test_*.py`` files are filtered; directories, conftests and helper
    modules are always collected as usual."""
    if not text or path.suffix != ".py" or not path.name.startswith("test_"):
        return False
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    if text not in source:
        return True
    return (
        text == "integration"
        and not sys.platform.startswith("linux")
        and _module_marks_linux_only(source)
    )


def hidden(items: Iterable[Any]) -> list[str]:
    """``file: marker`` for each marked test whose file does not name the marker."""
    marked = {
        (Path(item.path), mark.name)
        for item in items
        for mark in item.iter_markers()
        if mark.name in MARKERS
    }
    sources = {path: path.read_text("utf-8", "replace") for path, _ in marked}
    return sorted(
        f"{path}: {name}"
        for path, name in marked
        if path.name.startswith("test_") and name not in sources[path]
    )


class NamesItsMarkers:
    """Fails the collection of a test that the lane of its marker cannot see."""

    @pytest.hookimpl(tryfirst=True)  # before ``-m`` drops the tests of other lanes
    def pytest_collection_modifyitems(self, items: list[Any]) -> None:
        if found := hidden(items):
            raise pytest.UsageError(
                "a file must name each marker of its tests, or --collect-mentioning "
                "skips it: " + "; ".join(found)
            )


def _module_marks_linux_only(source: str) -> bool:
    """Only a module-wide, explicit platform mark can suppress collection."""
    if "from tests._integration_platform import LINUX_ONLY" not in source:
        return False
    try:
        nodes = ast.parse(source).body
    except SyntaxError:
        return False
    if not any(
        isinstance(node, ast.ImportFrom)
        and node.module == "tests._integration_platform"
        and any(
            name.name == "LINUX_ONLY" and name.asname is None for name in node.names
        )
        for node in nodes
    ):
        return False
    assignments = [
        node.value
        for node in nodes
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
    ]
    return (
        len(assignments) == 1
        and isinstance(assignments[0], ast.List | ast.Tuple)
        and any(
            isinstance(mark, ast.Name) and mark.id == "LINUX_ONLY"
            for mark in assignments[0].elts
        )
    )
