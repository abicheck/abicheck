# SPDX-License-Identifier: Apache-2.0
"""A pull request's part of the test lists, and what no part may leave out."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from _workflow_exec import bash_executable, require_bash
from _workflow_files import REPO_ROOT, UNLESS_CLOSED, read_repo_text

from tests import pytest_pr_slice as pr_slice


def _item(name: str, *marks: str) -> SimpleNamespace:
    return SimpleNamespace(
        nodeid=name, get_closest_marker=lambda mark: mark if mark in marks else None
    )


def _list(name: str, count: int, *marks: str) -> list[SimpleNamespace]:
    return [_item(f"{name}[{n}]", *marks) for n in range(count)]


TURNS = [f"tests/test_a.py::test_slow_{n}" for n in range(7)]
SLOW = [
    *TURNS,
    "tests/test_b.py::test_heavy",
    "tests/test_b.py::test_pair",
    "tests/test_compare_cost_budgets.py::test_budget",
]
ITEMS = [
    *_list("tests/test_a.py::test_long", 20, "integration"),
    *_list("tests/test_b.py::test_long", 4, "slow"),
    *_list("tests/test_a.py::test_short", 3, "integration"),
    *_list("tests/test_a.py::test_unit", 50),
    *_list("tests/test_b.py::test_heavy", 9),
    *_list("tests/test_b.py::test_pair", 2),
    _item("tests/test_compare_cost_budgets.py::test_budget"),
    *_list("tests/test_abi_edit_corpus.py::test_cell", 12, "integration"),
    *_list("tests/test_a.py::test_parity", 30, "integration", "abicc"),
    *(_item(name, "integration") for name in TURNS),
    *_list("tests/test_action_x.py::test_shell", 5),
    _item("tests/test_action_x.py::test_one"),
]
ALL = {item.nodeid for item in ITEMS}


def _kept(part: int, parts: int = 3, **options) -> set[str]:
    return ALL - pr_slice.leave_out(ITEMS, part, parts, slow=SLOW, **options)


@pytest.mark.parametrize("action", [False, True])
@pytest.mark.parametrize("parts", [1, 2, 3, 4])
def test_the_parts_together_run_everything(parts: int, action: bool) -> None:
    # The edit corpora take twice as many pull requests.
    kept = [_kept(part, parts, action=action) for part in range(parts * 2)]
    assert set().union(*kept) == ALL
    always = set.intersection(*kept)
    corpus = {name for name in ALL if "edit_corpus" in name}
    # Every other test runs in all parts, or in one of *parts* consecutive ones.
    if parts > 1:
        assert not corpus & always
        assert sum(len((k - always) - corpus) for k in kept) == 2 * len(
            ALL - always - corpus
        )
    assert sum(len(k & corpus) for k in kept) == len(corpus)
    sizes = [len(k) for k in kept]
    assert max(sizes) - min(sizes) <= 5


@pytest.mark.parametrize("part", [0, 1, 2])
def test_unit_short_and_parity_tests_run_in_every_part(part: int) -> None:
    always = {
        name
        for name in ALL
        if re.search(r"test_(unit|short|parity)\[|test_action_x|test_budget", name)
    }
    assert always <= _kept(part)
    pair = {name for name in ALL if "test_pair" in name}
    assert pair & _kept(part) in (set(), pair)
    assert not {n for n in ALL if "test_action_x" in n} <= _kept(part, action=True)


@pytest.mark.parametrize("part", [0, 1, 2])
@pytest.mark.parametrize("file", ["a", "b", "action_x"])
def test_a_changed_file_runs_whole(part: int, file: str) -> None:
    path = f"tests/test_{file}.py"
    kept = _kept(part, changed=[path], action=True)
    assert {name for name in ALL if name.startswith(f"{path}::")} <= kept


def test_the_environment_names_the_part() -> None:
    assert pr_slice.parse({}) is None
    assert pr_slice.parse({pr_slice.ENV: ""}) is None
    assert pr_slice.deselect(ITEMS, {}) == set()
    sliced = {pr_slice.ENV: "2418/3"}
    assert pr_slice.deselect(ITEMS, sliced)
    # A pytest started by a test runs what that test asked for.
    nested = {**sliced, "PYTEST_CURRENT_TEST": "tests/test_x.py::test_y (call)"}
    assert pr_slice.deselect(ITEMS, nested) == set()
    # Consecutive pull requests take different parts.
    parts = [pr_slice.parse({pr_slice.ENV: f"{n}/3"}) for n in (2418, 2419, 2420)]
    assert parts == [(2418, 3), (2419, 3), (2420, 3)]
    assert len({frozenset(_kept(number)) for number, _ in parts}) == 3
    for bad in ("2418", "/3", "a/3", "3/0", "-1/3"):
        with pytest.raises(ValueError, match=pr_slice.ENV):
            pr_slice.parse({pr_slice.ENV: bad})


def test_the_slow_list_names_tests_of_this_repository() -> None:
    names = json.loads(read_repo_text(pr_slice.SLOW_TESTS))
    assert names == sorted(set(names)) and names
    assert all((REPO_ROOT / name.split("::")[0]).is_file() for name in names)
    assert not any("[" in name for name in names)
    for file in pr_slice.KEPT:
        assert (REPO_ROOT / file).is_file()


def test_the_slow_list_sums_the_phases_of_a_test(tmp_path: Path) -> None:
    rows = [("a[1]", "setup", 1.0), ("a[2]", "call", 1.0), ("b", "call", 1.9)]
    file = tmp_path / "d.json"
    file.write_text(
        json.dumps([{"nodeid": n, "when": w, "duration": d} for n, w, d in rows])
    )
    assert pr_slice._slow_tests([str(file)]) == ["a"]


def _workflow(name: str) -> dict:
    import _yaml_fast

    return _yaml_fast.safe_load(read_repo_text(REPO_ROOT / ".github/workflows" / name))


@pytest.mark.parametrize("name", ["integration.yml", "sycl.yml", "clang-latest.yml"])
def test_only_an_ordinary_pull_request_is_sliced(name: str) -> None:
    doc = _workflow(name)
    value = doc["env"][pr_slice.ENV]
    assert "github.event_name == 'pull_request' &&" in value
    assert "!contains(" in value and "'ci:full'" in value
    assert value.endswith("|| '' }}")
    # Each sliced lane also runs unsliced on a schedule.
    assert doc.get("on", doc.get(True))["schedule"]
    text = read_repo_text(REPO_ROOT / ".github/workflows" / name)
    assert "ABICHECK_TEST_CHANGED=" in text


def test_the_linux_integration_lane_and_its_floor_run_nightly() -> None:
    jobs = _workflow("integration.yml")["jobs"]
    assert jobs["integration"]["if"] == UNLESS_CLOSED
    floor = next(
        step["run"]
        for step in jobs["edit-corpus-coverage"]["steps"]
        if "--check-floor" in step.get("run", "")
    )
    assert "floor=(--check-floor pr)" in floor
    assert 'if [ -n "${ABICHECK_TEST_SLICE:-}" ]' in floor


def _witnesses(out: Path, slice_: str, changed: str) -> dict[str, str]:
    """What seven witness commands wrote, on a pull request changing *changed*."""
    require_bash()
    script = "\n".join(
        [
            "set -euo pipefail",
            "nproc() { echo 2; }",
            f"git() {{ {changed}; }}",
            ". formal/experiments/parallel_witnesses.sh",
            *(
                f'python -c \'import sys; open(sys.argv[1], "a").write("x")\' "$1/{n}"'
                for n in range(7)
            ),
            "finish_witnesses",
        ]
    )
    run = subprocess.run(
        [bash_executable(), "-c", script, "-", str(out)],
        cwd=REPO_ROOT,
        env={**os.environ, "WITNESS_SLICE": slice_},
        text=True,
        capture_output=True,
    )
    assert run.returncode == 0, run.stderr
    return {file.name: file.read_text() for file in out.iterdir()}


_ALL_WITNESSES = {str(n): "x" for n in range(7)}


@pytest.mark.parametrize("parts", [1, 3])
def test_the_witness_parts_run_every_command_once(tmp_path: Path, parts: int) -> None:
    ran: list[int] = []
    for number in range(2418, 2418 + parts):
        before = len(list(tmp_path.iterdir()))
        after = _witnesses(tmp_path, f"{number}/{parts}", "echo docs/index.md")
        ran.append(len(after) - before)
    assert after == _ALL_WITNESSES
    assert max(ran) - min(ran) <= 1


@pytest.mark.parametrize(
    "changed", ["echo formal/experiments/noexcept.py", "return 128"]
)
def test_a_changed_experiment_or_unknown_change_runs_every_witness(
    tmp_path: Path, changed: str
) -> None:
    assert _witnesses(tmp_path, "2418/3", changed) == _ALL_WITNESSES
