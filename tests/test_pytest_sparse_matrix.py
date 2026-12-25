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
"""The sparse test matrix (``tests/pytest_sparse_matrix.py``).

The covering rule is checked against its definition on every small matrix, not
against its own helpers: a value of an axis that no kept cell uses is a lost
scenario.
"""

from __future__ import annotations

import itertools
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.pytest_sparse_matrix import covering_subset, enabled, sampled

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "shape", list(itertools.product((1, 2, 3), (1, 2, 3, 4), (1, 2, 5)))
)
def test_a_covering_subset_uses_every_value_and_stays_small(
    shape: tuple[int, ...],
) -> None:
    cells = [dict(enumerate(point)) for point in itertools.product(*map(range, shape))]
    kept = covering_subset(cells)
    for axis, size in enumerate(shape):
        assert {cells[i][axis] for i in kept} == set(range(size))
    # A full product is coverable by as many cells as its longest axis.
    assert len(kept) == max(shape)
    assert covering_subset(cells) == kept


@pytest.mark.parametrize("holes", range(1, 2**6 - 1))
def test_every_ragged_two_by_three_matrix_is_covered(holes: int) -> None:
    product = list(itertools.product(range(2), range(3)))
    cells = [
        {"a": a, "b": b} for bit, (a, b) in enumerate(product) if not holes >> bit & 1
    ]
    kept = covering_subset(cells)
    for axis in "ab":
        assert {cells[i][axis] for i in kept} == {cell[axis] for cell in cells}


def test_required_cells_are_kept_and_count_towards_coverage() -> None:
    cells = [{"a": a, "b": b} for a in range(3) for b in range(3)]
    kept = covering_subset(cells, required=[4, 5])
    assert {4, 5} <= kept
    assert len(kept) == 4


@pytest.mark.parametrize("sample", [1, 2, 5, 12])
def test_the_offsets_of_a_sample_partition_the_cases(sample: int) -> None:
    ids = [f"case{n:03}" for n in range(300)]
    slices = [{i for i in ids if sampled(i, sample, k)} for k in range(sample)]
    assert sum(map(len, slices)) == len(ids) == len(set().union(*slices))
    assert all(slices)


def test_the_environment_selects_the_mode_and_a_typo_is_an_error() -> None:
    name = "ABICHECK_TEST_MATRIX"
    assert enabled({name: "sparse"})
    assert not any(enabled(env) for env in ({}, {name: ""}, {name: "full"}))
    with pytest.raises(ValueError, match=name):
        enabled({name: "spares"})


_SUITE = """
import pytest

pairs = pytest.mark.parametrize("b", range(4))
threes = pytest.mark.parametrize("a", range(3))

@threes
@pairs
def test_unit(a, b): pass

@pytest.mark.integration
@threes
@pairs
def test_cover(a, b): pass

@pytest.mark.slow
@pytest.mark.sparse_matrix(axes=("a",))
@threes
@pairs
def test_axes(a, b): pass

@pytest.mark.integration
@pytest.mark.sparse_matrix(sample=2)
@pytest.mark.parametrize("a", range(40))
def test_sample(a): pass

@pytest.mark.integration
@pytest.mark.sparse_matrix(sample=1000, axes=("b",))
@threes
@pairs
def test_both(a, b): pass

@pytest.mark.integration
@pytest.mark.sparse_matrix(sample=2)
@pytest.mark.parametrize("a", [f"case{n}/{side}" for n in range(40) for side in "ab"])
def test_sides(a): pass

@pytest.mark.integration
@pytest.mark.sparse_matrix(full_only=True)
def test_replay(): pass

@pytest.mark.integration
def test_single(): pass

@pytest.mark.integration
@pytest.mark.parametrize(
    "a", [0, pytest.param(0, marks=pytest.mark.xfail), pytest.param(0, marks=pytest.mark.known_gap_canary)]
)
def test_known(a): pass
"""


def _collect(tmp_path: Path, mode: str, suite: str = _SUITE) -> tuple[int, dict, str]:
    """Collect *suite* under this repository's own selection rule."""
    (tmp_path / "conftest.py").write_text(
        "from tests import pytest_sparse_matrix as sparse\n"
        "import pytest\n"
        "def pytest_configure(config):\n"
        "    for m in ('integration', 'slow', 'sparse_matrix', 'known_gap_canary'):\n"
        "        config.addinivalue_line('markers', m)\n"
        "def pytest_collection_modifyitems(config, items):\n"
        "    from tests.conftest import _apply_sparse_matrix\n"
        "    _apply_sparse_matrix(config, items)\n",
        encoding="utf-8",
    )
    (tmp_path / "test_suite.py").write_text(suite, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    import os

    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=tmp_path,
        env={
            **os.environ,
            "ABICHECK_TEST_MATRIX": mode,
            # The pull request's own slice would thin the inner run as well.
            "ABICHECK_TEST_SLICE": "",
            "PYTEST_ADDOPTS": "",
            "PYTHONPATH": str(REPO_ROOT),
        },
        text=True,
        capture_output=True,
    )
    counts: dict[str, int] = {}
    for line in run.stdout.splitlines():
        if "::" in line and line.startswith("test_suite.py"):
            name = line.split("::")[1].split("[")[0]
            counts[name] = counts.get(name, 0) + 1
    return run.returncode, counts, run.stdout + run.stderr


def test_a_sparse_run_thins_only_the_marked_lanes(tmp_path: Path) -> None:
    code, full, output = _collect(tmp_path, "full")
    assert code == 0, output
    assert full == {
        "test_unit": 12,
        "test_cover": 12,
        "test_axes": 12,
        "test_sample": 40,
        "test_both": 12,
        "test_sides": 80,
        "test_replay": 1,
        "test_single": 1,
        "test_known": 3,
    }
    code, sparse, output = _collect(tmp_path, "sparse")
    assert code == 0, output
    assert 0 < sparse.pop("test_sample") < 40
    assert 4 <= sparse.pop("test_both") < 12
    # Both sides of a chosen case, and nothing of the others.
    sides = {}
    for case, side in re.findall(r"test_sides\[(case\d+)/(.)\]", output):
        sides.setdefault(case, []).append(side)
    assert all(kept == ["a", "b"] for kept in sides.values())
    assert set(sides) == {f"case{n}" for n in range(40) if sampled(f"case{n}", 2, 0)}
    assert sparse.pop("test_sides") == 2 * len(sides)
    assert sparse == {
        "test_unit": 12,
        "test_cover": 4,
        "test_axes": 3,
        "test_single": 1,
        "test_known": 2,
    }


@pytest.mark.parametrize(
    "options",
    ["axes=('missing',)", "sample=3, offset=3", "sampel=3", "full_only=False"],
)
def test_a_bad_marker_option_stops_the_run(tmp_path: Path, options: str) -> None:
    suite = (
        "import pytest\n"
        "@pytest.mark.integration\n"
        f"@pytest.mark.sparse_matrix({options})\n"
        "@pytest.mark.parametrize('a', range(3))\n"
        "def test_bad(a): pass\n"
    )
    code, _, output = _collect(tmp_path, "sparse", suite)
    assert code == 4, output
    assert "sparse_matrix" in output or "missing" in output


def test_a_certifying_cell_is_left_to_the_full_run(tmp_path: Path) -> None:
    """The rule covers the axes with the other cells, wherever the marked one is."""
    full_only = "marks=pytest.mark.sparse_matrix(full_only=True)"
    replay, lean = f"pytest.param(False, id='all', {full_only})", "True"
    suite = "import pytest\n"
    for name, values in {
        "first": (replay, lean),
        "last": (lean, replay),
        "only": (replay,),
    }.items():
        suite += (
            "@pytest.mark.integration\n"
            "@pytest.mark.parametrize('backend', ['clang', 'castxml'])\n"
            f"@pytest.mark.parametrize('reduced', [{', '.join(values)}])\n"
            f"def test_{name}(reduced, backend): pass\n"
        )
    code, full, output = _collect(tmp_path, "full", suite)
    assert code == 0, output
    assert full == {"test_first": 4, "test_last": 4, "test_only": 2}
    code, sparse, output = _collect(tmp_path, "sparse", suite)
    assert code == 0, output
    assert sparse == {"test_first": 2, "test_last": 2}
    assert "all" not in re.findall(r"\[(\w+)-", output)
    assert set(re.findall(r"-(\w+)\]", output)) == {"clang", "castxml"}
