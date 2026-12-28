# SPDX-License-Identifier: Apache-2.0
"""Give each pull request its own part of the long and the slow tests.

The sparse matrix (``tests/pytest_sparse_matrix.py``) still runs every value of
every axis, so a test over 200 examples runs 200 times on each push. With
``ABICHECK_TEST_SLICE=<pull request number>/<parts>`` a run takes one part of

* the cells of an ``integration`` or ``slow`` test that has more than
  ``SHORT`` of them left after the sparse selection, and of any other test
  recorded in ``tests/rotating_tests.json`` (at least ``SLOW_SECONDS`` seconds
  over all its cells);
* the tests of that file with ``SHORT`` cells or fewer, whole, in turn;
* with ``ABICHECK_SLICE_SHORT_TESTS=1``, every other ``integration`` or ``slow``
  test, whole, in turn: the SYCL lane, whose tests are not in that file; and
* with ``ABICHECK_SLICE_ACTION_TESTS=1``, the unit tests of the Action's shell
  (``tests/pr_unit_selection.py`` says when).

A test is cut into more parts than that when it is expensive: into as many as
make one part ``SHARE_SECONDS`` of its recorded time, up to ``MOST_PARTS``. A few
long lists hold most of the time, and the cheap ones keep their coverage. Tests
that hold a recorded budget (``KEPT``) always run, since the change must update
the record.

Everything else runs in every pull request, and so does every test file the
pull request changes (``ABICHECK_TEST_CHANGED``, its changed paths). Consecutive
pull requests take consecutive parts. The pushes to ``main`` set no slice.

The scheduled runs of the integration lanes take parts by the date (UTC):
``day/2`` on the six nights before the weekly run, so that a test waits at most a
week, and ``week/4`` for the full matrix, which four weeks complete. The weekly
part keeps the edit corpus's pull-request tier whole (``WEEKLY_KEPT``), since
its coverage floor is judged on it.

Parity tests against other tools are never sliced: their steps require a
minimum count.

Refresh the recorded seconds from the ``*-durations-*`` artifacts of unsliced
runs: a push to ``main``, and an integration run dispatched with the ``sparse``
matrix. Tests in none of them keep their record. A sliced run (nightly, weekly)
would record a part of a list as the whole::

    python -m tests.pytest_pr_slice *-durations-shard*.json
"""

from __future__ import annotations

import fnmatch
import json
import math
import os
import sys
import zlib
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from tests.pr_unit_selection import ACTION_TESTS

ENV = "ABICHECK_TEST_SLICE"
CHANGED = "ABICHECK_TEST_CHANGED"
ACTION = "ABICHECK_SLICE_ACTION_TESTS"
SHORT_TESTS = "ABICHECK_SLICE_SHORT_TESTS"
#: A test with at most this many cells keeps all of them.
SHORT = 3
#: Seconds above which a test joins ``rotating_tests.json``.
SLOW_SECONDS = 2.0
#: The seconds of one test that a pull request runs, if it can be cut that far.
SHARE_SECONDS = 10.0
MOST_PARTS = 24
#: The ``<parts>`` that the pull-request workflows pass.
PULL_REQUEST_PARTS = 3
#: What a scheduled run counts, and its ``MOST_PARTS``: a round of nights takes a
#: week, one of weeks takes four.
PERIODS = {"day": 6, "week": 4}
SLOW_TESTS = Path(__file__).with_name("rotating_tests.json")
_SLICED_LANES = ("integration", "slow")
_NEVER = ("libabigail", "abicc")
KEPT = (
    "tests/test_compare_call_complexity.py",
    "tests/test_compare_cost_budgets.py",
    "tests/test_compare_repeat_audit.py",
)
#: The files that record the ``pr`` tier of ``abiforge/coverage_ledger.json``.
WEEKLY_KEPT = (
    "tests/test_abi_edit_corpus.py",
    "tests/test_abi_edit_corpus_matrix.py",
    "tests/test_abi_edit_corpus_second.py",
)


def _period(environ: Mapping[str, str]) -> str:
    """``day`` or ``week`` in a scheduled run's slice, else empty."""
    name = environ.get(ENV, "").partition("/")[0]
    return name if name in PERIODS else ""


def _count(period: str, day: date) -> int:
    """The weeks up to *day*, or the nights without the Sundays, which are the
    weekly run's: the sixth night after any other is then a week later."""
    weeks, weekday = divmod(day.toordinal() - 1, 7)  # 0 is Monday
    return weeks if period == "week" else weeks * 6 + weekday


def parse(
    environ: Mapping[str, str] = os.environ, today: date | None = None
) -> tuple[int, int] | None:
    """``(number, parts)``; ``None`` without a slice."""
    text = environ.get(ENV, "")
    if not text:
        return None
    number, _, parts = text.partition("/")
    if period := _period(environ):
        number = str(_count(period, today or datetime.now(UTC).date()))
    if not (number.isdecimal() and parts.isdecimal() and int(parts) > 0):
        raise ValueError(
            f"{ENV} must be NUMBER/PARTS, day/PARTS or week/PARTS, got {text!r}"
        )
    return int(number), int(parts)


def _others(ids: Iterable[str], number: int, parts: int) -> set[str]:
    return {name for n, name in enumerate(ids) if n % parts != number % parts}


def parts_of(seconds: float, parts: int, most: int = MOST_PARTS) -> int:
    """How many runs share a test that takes *seconds*."""
    return max(parts, min(most, math.ceil(seconds / SHARE_SECONDS)))


def _first(test: str) -> int:
    """Where *test* starts counting, so that the long lists do not all give
    their first cell to the same pull request."""
    return zlib.crc32(test.encode("utf-8"))


def _among(file: str, globs: Iterable[str]) -> bool:
    return any(fnmatch.fnmatch(file, glob) for glob in globs)


def leave_out(
    items: Sequence[Any],
    number: int,
    parts: int,
    *,
    slow: Mapping[str, float],
    changed: Iterable[str] = (),
    action: bool = False,
    short: bool = False,
    most: int = MOST_PARTS,
) -> set[str]:
    """Node ids among *items* that another pull request's part runs."""
    changed = set(changed)
    groups: dict[str, list[str]] = {}
    turns: dict[int, list[str]] = {}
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
        share = parts_of(slow.get(test, 0.0), parts, most)
        if len(names) > SHORT:
            dropped |= _others(names, number + _first(test), share)
        elif short or test in slow:
            turns.setdefault(share, []).append(test)
    for share, tests in turns.items():
        for test in _others(sorted(tests), number, share):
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
    period = _period(environ)
    return leave_out(
        items,
        *position,
        slow=json.loads(SLOW_TESTS.read_text(encoding="utf-8")),
        changed=WEEKLY_KEPT if period == "week" else environ.get(CHANGED, "").split(),
        action=environ.get(ACTION) == "1",
        short=environ.get(SHORT_TESTS) == "1",
        most=PERIODS[period] if period else MOST_PARTS,
    )


def _seconds(files: Iterable[str]) -> dict[str, float]:
    """What each test, without its parameters, took in all."""
    seconds: dict[str, float] = {}
    for file in files:
        for row in json.loads(Path(file).read_text(encoding="utf-8")):
            test = row["nodeid"].split("[", 1)[0]
            seconds[test] = seconds.get(test, 0.0) + row["duration"]
    return seconds


def refresh(known: Mapping[str, float], files: Iterable[str]) -> dict[str, float]:
    """*known* with the times in *files*. A known test stays when it is faster now,
    so that one near ``SLOW_SECONDS`` does not come and go."""
    merged = {**known, **_seconds(files)}
    return {
        name: round(merged[name], 1)
        for name in sorted(merged)
        if name in known or merged[name] >= SLOW_SECONDS
    }


if __name__ == "__main__":
    recorded = json.loads(SLOW_TESTS.read_text(encoding="utf-8"))
    SLOW_TESTS.write_text(
        json.dumps(refresh(recorded, sys.argv[1:]), indent=1) + "\n",
        encoding="utf-8",
    )
