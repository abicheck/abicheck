# SPDX-License-Identifier: Apache-2.0
"""Give each pull request its own third of the long and the slow test lists.

The sparse matrix (``tests/pytest_sparse_matrix.py``) still runs every value of
every axis, so a test over 200 examples runs 200 times on each push. With
``ABICHECK_TEST_SLICE=<pull request number>/<parts>`` a run takes one part of

* the cells of an ``integration`` or ``slow`` test that has more than
  ``SHORT`` of them left after the sparse selection; and
* the tests of ``tests/rotating_tests.json``, which are the slowest ones; and
* with ``ABICHECK_SLICE_ACTION_TESTS=1``, the unit tests of the Action's shell
  (``tests/pr_unit_selection.py`` says when).

Everything else runs in every pull request, and so does every test file the
pull request changes (``ABICHECK_TEST_CHANGED``, its changed paths). Consecutive
pull requests take consecutive parts. The scheduled runs and the pushes to
``main`` set no slice: integration and slow tests all run every night, the SYCL
and newest-clang lanes every week.

Parity tests against other tools are never sliced: their steps require a
minimum count.

Refresh the list of slow tests from the ``integration-durations-*`` artifacts::

    python -m tests.pytest_pr_slice integration-durations-shard*.json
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
SLOW_SECONDS = 15.0
SLOW_TESTS = Path(__file__).with_name("rotating_tests.json")
_SLICED_LANES = ("integration", "slow")
_NEVER = ("libabigail", "abicc")


def parse(environ: Mapping[str, str] = os.environ) -> tuple[int, int] | None:
    """``(part, parts)`` with ``0 <= part < parts``; ``None`` without a slice."""
    text = environ.get(ENV, "")
    if not text:
        return None
    number, _, parts = text.partition("/")
    if not (number.isdecimal() and parts.isdecimal() and int(parts) > 0):
        raise ValueError(f"{ENV} must be NUMBER/PARTS, got {text!r}")
    return int(number) % int(parts), int(parts)


def _others(ids: Iterable[str], part: int, parts: int) -> set[str]:
    return {name for n, name in enumerate(ids) if n % parts != part}


def leave_out(
    items: Sequence[Any],
    part: int,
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
        if file in changed or any(item.get_closest_marker(m) for m in _NEVER):
            continue
        if any(item.get_closest_marker(m) for m in _SLICED_LANES):
            groups.setdefault(test, []).append(name)
        elif action and any(fnmatch.fnmatch(file, glob) for glob in ACTION_TESTS):
            shell.setdefault(file, []).append(name)
    dropped: set[str] = set()
    for names in groups.values():
        if len(names) > SHORT:
            dropped |= _others(names, part, parts)
        else:
            turns += [name for name in names if name in slow]
    dropped |= _others(sorted(turns), part, parts)
    for names in shell.values():
        dropped |= _others(names, part, parts)
    return dropped


def deselect(items: Sequence[Any], environ: Mapping[str, str] = os.environ) -> set[str]:
    """The node ids this run's environment leaves to another run."""
    position = parse(environ)
    if position is None:
        return set()
    return leave_out(
        items,
        *position,
        slow=json.loads(SLOW_TESTS.read_text(encoding="utf-8")),
        changed=environ.get(CHANGED, "").split(),
        action=environ.get(ACTION) == "1",
    )


def _slow_tests(files: Iterable[str]) -> list[str]:
    seconds: dict[str, float] = {}
    for file in files:
        for row in json.loads(Path(file).read_text(encoding="utf-8")):
            seconds[row["nodeid"]] = seconds.get(row["nodeid"], 0.0) + row["duration"]
    return sorted(name for name, spent in seconds.items() if spent >= SLOW_SECONDS)


if __name__ == "__main__":
    SLOW_TESTS.write_text(
        json.dumps(_slow_tests(sys.argv[1:]), indent=1) + "\n", encoding="utf-8"
    )
