# SPDX-License-Identifier: Apache-2.0
"""Give each pull request its own part of the long and the slow tests.

The sparse matrix (``tests/pytest_sparse_matrix.py``) still runs every value of
every axis, so a test over 200 examples runs 200 times on each push. With
``ABICHECK_TEST_SLICE=<pull request number>/<parts>`` a run takes one part of

* the cells of an ``integration`` or ``slow`` test that has more than
  ``SHORT`` of them left after the sparse selection, and of any other test
  named in ``tests/rotating_tests.json`` (at least ``SLOW_SECONDS`` seconds
  over all its cells);
* the tests of that file with ``SHORT`` cells or fewer, whole, in turn; and
* with ``ABICHECK_SLICE_ACTION_TESTS=1``, the unit tests of the Action's shell
  (``tests/pr_unit_selection.py`` says when).

The edit corpora (``THIN``) are cut into twice as many parts: a cell is two full
dumps, and edit-corpus-tiers.yml replays them on a schedule. Tests that hold a
recorded budget (``KEPT``) always run, since the change must update the record.

Everything else runs in every pull request, and so does every test file the
pull request changes (``ABICHECK_TEST_CHANGED``, its changed paths). Consecutive
pull requests take consecutive parts. The scheduled runs and the pushes to
``main`` set no slice: integration and slow tests all run every night, the SYCL
and newest-clang lanes every week.

Parity tests against other tools are never sliced: their steps require a
minimum count.

Refresh the list of slow tests from the ``*-durations-*`` artifacts
of an unsliced run (names already listed stay)::

    python -m tests.pytest_pr_slice *-durations-shard*.json
"""

from __future__ import annotations

import fnmatch
import json
import os
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from tests.pr_unit_selection import ACTION_TESTS

ENV = "ABICHECK_TEST_SLICE"
CHANGED = "ABICHECK_TEST_CHANGED"
ACTION = "ABICHECK_SLICE_ACTION_TESTS"
#: A test with at most this many cells keeps all of them.
SHORT = 3
#: Seconds above which a test joins ``rotating_tests.json``.
SLOW_SECONDS = 2.0
SLOW_TESTS = Path(__file__).with_name("rotating_tests.json")
_SLICED_LANES = ("integration", "slow")
_NEVER = ("libabigail", "abicc")
THIN = ("tests/test_abi_edit_corpus*.py", "tests/test_edit_corpus_source_evidence.py")
KEPT = (
    "tests/test_compare_call_complexity.py",
    "tests/test_compare_cost_budgets.py",
    "tests/test_compare_repeat_audit.py",
)


def parse(environ: Mapping[str, str] = os.environ) -> tuple[int, int] | None:
    """``(number, parts)``; ``None`` without a slice."""
    text = environ.get(ENV, "")
    if not text:
        return None
    number, _, parts = text.partition("/")
    if not (number.isdecimal() and parts.isdecimal() and int(parts) > 0):
        raise ValueError(f"{ENV} must be NUMBER/PARTS, got {text!r}")
    return int(number), int(parts)


def _others(ids: Iterable[str], number: int, parts: int) -> set[str]:
    return {name for n, name in enumerate(ids) if n % parts != number % parts}


def _among(file: str, globs: Iterable[str]) -> bool:
    return any(fnmatch.fnmatch(file, glob) for glob in globs)


def leave_out(
    items: Sequence[Any],
    number: int,
    parts: int,
    *,
    slow: Iterable[str],
    changed: Iterable[str] = (),
    action: bool = False,
) -> set[str]:
    """Node ids among *items* that another pull request's part runs."""
    changed, slow = set(changed), set(slow)
    groups: dict[str, list[str]] = {}
    turns: list[str] = []
    shell: dict[str, list[str]] = {}
    for item in items:
        name, test = item.nodeid, item.nodeid.split("[", 1)[0]
        file = name.split("::", 1)[0]
        if (
            file in changed
            or file in KEPT
            or any(item.get_closest_marker(m) for m in _NEVER)
        ):
            continue
        lane = any(item.get_closest_marker(m) for m in _SLICED_LANES)
        if action and not lane and _among(file, ACTION_TESTS):
            shell.setdefault(file, []).append(name)
        elif lane or test in slow:
            groups.setdefault(test, []).append(name)
    dropped: set[str] = set()
    for test, names in groups.items():
        if len(names) > SHORT:
            thin = _among(test.split("::", 1)[0], THIN)
            dropped |= _others(names, number, parts * 2 if thin else parts)
        elif test in slow:
            turns.append(test)
    for test in _others(sorted(turns), number, parts):
        dropped.update(groups[test])
    for names in shell.values():
        dropped |= _others(names, number, parts)
    return dropped


def deselect(items: Sequence[Any], environ: Mapping[str, str] = os.environ) -> set[str]:
    """The node ids this run's environment leaves to another run.

    None in a pytest that a running test started: that test names what it
    needs, and inherits the slice only by accident.
    """
    position = parse(environ)
    if position is None or "PYTEST_CURRENT_TEST" in environ:
        return set()
    return leave_out(
        items,
        *position,
        slow=json.loads(SLOW_TESTS.read_text(encoding="utf-8")),
        changed=environ.get(CHANGED, "").split(),
        action=environ.get(ACTION) == "1",
    )


def _slow_tests(files: Iterable[str]) -> list[str]:
    """The tests, without their parameters, that took ``SLOW_SECONDS`` in all."""
    seconds: dict[str, float] = {}
    for file in files:
        for row in json.loads(Path(file).read_text(encoding="utf-8")):
            test = row["nodeid"].split("[", 1)[0]
            seconds[test] = seconds.get(test, 0.0) + row["duration"]
    return [name for name, spent in seconds.items() if spent >= SLOW_SECONDS]


if __name__ == "__main__":
    known = {name for name in json.loads(SLOW_TESTS.read_text(encoding="utf-8"))}
    SLOW_TESTS.write_text(
        json.dumps(sorted(known.union(_slow_tests(sys.argv[1:]))), indent=1) + "\n",
        encoding="utf-8",
    )
