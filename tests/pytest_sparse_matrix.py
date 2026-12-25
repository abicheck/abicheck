# SPDX-License-Identifier: Apache-2.0
"""Run a covering subset of a parametrized toolchain matrix.

``ABICHECK_TEST_MATRIX=sparse`` (pull requests and the nightly run) thins the
``integration`` and ``slow`` tests, whose every cell compiles or replays
something. Unset, or ``full`` (local runs and the weekly CI run), every cell
runs. Ordinary unit tests are never thinned.

The default rule, per test function: every value of every parametrized axis
runs at least once, and combinations of values are not enumerated. Among cells
that cover equally many new values, the one whose values were used least wins,
so ``case x backend`` alternates backends instead of running each case on all.
A one-axis matrix is therefore kept whole.

``@pytest.mark.sparse_matrix(...)`` changes the rule for one test:

* ``axes=("variation", "backend")`` -- cover only these axes;
* ``sample=N, offset=K`` -- keep the cells whose id, up to its first ``/``,
  hashes to K modulo N. For sweeps of one shared case list (the example
  catalog): sweeps with different offsets split the list between them, and each
  sweep still sees 1/N of it. With ``axes=`` too, the cells that cover those
  axes are added;
* ``full_only=True`` -- skip the test in a sparse run. For a test that replays
  the full space to certify a reduced set the sparse run already checks. On one
  ``pytest.param`` it skips that parameter's cells, and the rule picks among the
  others.

Under the covering rule, a cell marked ``known_gap_canary`` or ``xfail`` always runs. Selection is a
pure function of the collected items, so all xdist workers agree.
"""

from __future__ import annotations

import os
import zlib
from collections import Counter
from collections.abc import Hashable, Iterable, Mapping, Sequence
from typing import Any

ENV = "ABICHECK_TEST_MATRIX"
MARKER = "sparse_matrix"
_THINNED_LANES = ("integration", "slow")
_ALWAYS_RUN = ("known_gap_canary", "xfail")

Cell = Mapping[str, Hashable]


def enabled(environ: Mapping[str, str] = os.environ) -> bool:
    """Whether this run is sparse; an unknown value is an error, not ``full``."""
    value = environ.get(ENV) or "full"
    if value not in {"full", "sparse"}:
        raise ValueError(f"{ENV} must be 'full' or 'sparse', got {value!r}")
    return value == "sparse"


def covering_subset(cells: Sequence[Cell], required: Iterable[int] = ()) -> set[int]:
    """Indices of cells that together use every (axis, value) of *cells*.

    Greedy: most uncovered values first, then least-used values, then order.
    """
    values = [frozenset(cell.items()) for cell in cells]
    selected: set[int] = set()
    used: Counter[tuple[str, Hashable]] = Counter()

    def take(index: int) -> None:
        selected.add(index)
        used.update(values[index])

    for index in required:
        take(index)
    uncovered = set().union(*values) - set(used)
    while uncovered:
        take(
            min(
                (i for i in range(len(cells)) if i not in selected),
                key=lambda i: (
                    -len(values[i] & uncovered),
                    sum(used[value] for value in values[i]),
                    i,
                ),
            )
        )
        uncovered -= set(used)
    return selected


def sampled(case_id: str, sample: int, offset: int) -> bool:
    """Whether *case_id* is in slice *offset* of *sample* (a stable hash)."""
    return zlib.crc32(case_id.encode("utf-8")) % sample == offset


def _hashable(value: Any) -> Hashable:
    try:
        hash(value)
    except TypeError:
        # Equal unhashable values count as different: that only keeps more.
        return ("id", id(value))
    # 1 == True == 1.0, but they are different test inputs.
    return (type(value), value)


def _full_only(item: Any) -> bool:
    marker = item.get_closest_marker(MARKER)
    return marker is not None and marker.kwargs == {"full_only": True}


def _keep(items: Sequence[Any]) -> set[int]:
    sparse = [index for index, item in enumerate(items) if not _full_only(item)]
    if not sparse:
        return set()
    if len(sparse) < len(items):
        return {sparse[kept] for kept in _keep([items[i] for i in sparse])}
    marker = items[0].get_closest_marker(MARKER)
    options = dict(marker.kwargs) if marker else {}
    if "sample" in options:
        sample, offset = options.pop("sample"), options.pop("offset", 0)
        if set(options) - {"axes"} or not 0 <= offset < sample:
            raise ValueError(f"bad {MARKER} options on {items[0].nodeid}")
        chosen = {
            index
            for index, item in enumerate(items)
            if sampled(item.callspec.id.partition("/")[0], sample, offset)
        }
        if not options:
            return chosen or {0}
        return chosen | _covering(items, options["axes"])
    axes = options.pop("axes", None)
    if options:
        raise ValueError(f"unknown {MARKER} options on {items[0].nodeid}: {options}")
    if getattr(items[0], "callspec", None) is None:
        return set(range(len(items)))
    return _covering(items, axes)


def _covering(items: Sequence[Any], axes: Iterable[str] | None) -> set[int]:
    names = set(items[0].callspec.params)
    if axes is not None and not set(axes) <= names:
        raise ValueError(f"{items[0].nodeid} has no axis {set(axes) - names}")
    required = [
        index
        for index, item in enumerate(items)
        if any(item.get_closest_marker(name) for name in _ALWAYS_RUN)
    ]
    return covering_subset(
        [
            {
                name: _hashable(value)
                for name, value in item.callspec.params.items()
                if axes is None or name in axes
            }
            for item in items
        ],
        required,
    )


def deselect(items: Sequence[Any]) -> set[str]:
    """Node ids the sparse matrix leaves to the full run."""
    groups: dict[str, list[Any]] = {}
    for item in items:
        if any(item.get_closest_marker(name) for name in _THINNED_LANES):
            groups.setdefault(item.nodeid.split("[", 1)[0], []).append(item)
    dropped: set[str] = set()
    for group in groups.values():
        kept = _keep(group)
        dropped.update(
            item.nodeid for index, item in enumerate(group) if index not in kept
        )
    return dropped
