# SPDX-License-Identifier: Apache-2.0
"""A pull request's part of the test lists, and what no part may leave out."""

from __future__ import annotations

import json
import os
import re
import subprocess
from datetime import date, timedelta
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
SLOW = {
    **dict.fromkeys(TURNS, 5.0),
    "tests/test_b.py::test_heavy": 9.0,
    "tests/test_b.py::test_pair": 9.0,
    "tests/test_compare_cost_budgets.py::test_budget": 500.0,
    # Expensive: six and twelve parts, whatever the lane asks for.
    "tests/test_abi_edit_corpus.py::test_cell": 60.0,
    "tests/test_b.py::test_costly_pair": 120.0,
}
EXPENSIVE = {"test_cell": 6, "test_costly_pair": 12}
ITEMS = [
    *_list("tests/test_a.py::test_long", 20, "integration"),
    *_list("tests/test_b.py::test_long", 4, "slow"),
    *_list("tests/test_a.py::test_short", 3, "integration"),
    *_list("tests/test_a.py::test_unit", 50),
    *_list("tests/test_b.py::test_heavy", 9),
    *_list("tests/test_b.py::test_pair", 2),
    *_list("tests/test_b.py::test_costly_pair", 2),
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
    # Twelve consecutive pull requests are whole rounds of 1, 2, 3, 4, 6 and 12.
    kept = [_kept(part, parts, action=action) for part in range(12)]
    assert set().union(*kept) == ALL
    always = set.intersection(*kept)
    for name in ALL:
        # A test runs in every pull request, or in one of each round.
        test = name.split("::")[1].split("[")[0]
        rounds = EXPENSIVE.get(test, parts)
        ran = [n for n, names in enumerate(kept) if name in names]
        if name not in always:
            assert ran == list(range(ran[0], 12, rounds)), name
        else:
            assert test not in EXPENSIVE
    sizes = [len(k) for k in kept]
    assert max(sizes) - min(sizes) <= 9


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


@pytest.mark.parametrize("seconds", [0.0, 2.0, 29.9, 31.0, 95.0, 240.0, 9000.0])
def test_a_part_costs_its_share_until_the_most_parts(seconds: float) -> None:
    parts = pr_slice.parts_of(seconds, 3)
    assert 3 <= parts <= pr_slice.MOST_PARTS
    if parts < pr_slice.MOST_PARTS:
        assert seconds / parts <= pr_slice.SHARE_SECONDS
    if parts > 3:
        assert seconds / (parts - 1) > pr_slice.SHARE_SECONDS


def test_long_lists_do_not_all_start_in_one_pull_request() -> None:
    lists = [f"tests/test_a.py::test_long_{n}" for n in range(40)]
    items = [item for name in lists for item in _list(name, 4, "integration")]
    slow = dict.fromkeys(lists, 9000.0)
    names = {item.nodeid for item in items}
    kept = [
        len(names - pr_slice.leave_out(items, part, 3, slow=slow)) for part in range(24)
    ]
    assert sum(kept) == len(names)
    # 160 cells over 24 pull requests; counted from zero, four would run them all.
    assert max(kept) <= 20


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
    for bad in ("2418", "/3", "a/3", "3/0", "-1/3", "day", "week/0", "month/2"):
        with pytest.raises(ValueError, match=pr_slice.ENV):
            pr_slice.parse({pr_slice.ENV: bad})


@pytest.mark.parametrize("start", [date(2026, 12, 28), date(2027, 3, 1)])
def test_the_scheduled_runs_take_every_part(start: date) -> None:
    """*start* is a Monday. No test waits longer than a week for its night, and
    four Sundays run all."""

    def kept(spec: str, day: date) -> set[str]:
        number, parts = pr_slice.parse({pr_slice.ENV: spec}, day) or (0, 0)
        most = pr_slice.PERIODS[spec.partition("/")[0]]
        return ALL - pr_slice.leave_out(ITEMS, number, parts, slow=SLOW, most=most)

    nights = {
        n: kept("day/2", start + timedelta(days=n)) for n in range(28) if n % 7 != 6
    }
    assert max(map(len, nights.values())) < len(ALL)
    for name in ALL:
        ran = [n for n, names in nights.items() if name in names]
        gaps = [b - a for a, b in zip([-1, *ran], [*ran, 28], strict=True)]
        assert max(gaps) <= 7, name
    weeks = [kept("week/4", start + timedelta(days=6 + 7 * n)) for n in range(4)]
    assert set().union(*weeks) == ALL and max(map(len, weeks)) < len(ALL)
    # A late or repeated run of the same week takes the same part.
    week = {
        pr_slice.parse({pr_slice.ENV: "week/4"}, start + timedelta(days=n))
        for n in range(7)
    }
    assert len(week) == 1


def test_the_weekly_part_keeps_the_tier_that_its_floor_judges(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    corpus = [
        item
        for file in pr_slice.WEEKLY_KEPT
        for item in _list(f"{file}::test_cell", 40, "integration")
    ]
    left = {
        spec: pr_slice.deselect(corpus, {pr_slice.ENV: spec})
        for spec in ("week/4", "day/2", "2418/3")
    }
    assert not left["week/4"] and left["day/2"] and left["2418/3"]
    # They are the integration modules that write the tier's records, one of them
    # through the check it imports from another.
    record = re.compile(
        r'make_record\(\s*"pr"|check_cell\([^)]*"pr"\)|_assert_edit_ground_truth\('
    )
    writers = set()
    for path in (REPO_ROOT / "tests").glob("test_*.py"):
        text = read_repo_text(path)
        if path.name != Path(__file__).name and "mark.integration" in text:
            if record.search(text):
                writers.add(f"tests/{path.name}")
    assert writers == set(pr_slice.WEEKLY_KEPT)


def test_the_slow_list_names_tests_of_this_repository() -> None:
    names = json.loads(read_repo_text(pr_slice.SLOW_TESTS))
    assert list(names) == sorted(names) and names
    assert all(seconds >= 0 for seconds in names.values())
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
    assert pr_slice.refresh({}, [str(file)]) == {"a": 2.0}
    # A known test takes its new time, or keeps the record when it did not run.
    known = {"b": 5.0, "c": 7.0}
    assert pr_slice.refresh(known, [str(file)]) == {"a": 2.0, "b": 1.9, "c": 7.0}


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
    nights = "|| github.event.schedule == '37 2 * * 1-6' && 'day/2' "
    weeks = "|| github.event.schedule == '37 2 * * 0' && 'week/4' "
    assert (nights + weeks in value) == (name == "integration.yml")
    assert f"format('{{0}}/{pr_slice.PULL_REQUEST_PARTS}'," in value
    # Each sliced lane also runs on a schedule, in turns that complete it.
    assert doc.get("on", doc.get(True))["schedule"]
    text = read_repo_text(REPO_ROOT / ".github/workflows" / name)
    assert "ABICHECK_TEST_CHANGED=" in text


def test_the_linux_integration_lane_runs_nightly_and_its_floor_weekly() -> None:
    jobs = _workflow("integration.yml")["jobs"]
    assert jobs["integration"]["if"] == UNLESS_CLOSED
    floor = next(
        step["run"]
        for step in jobs["edit-corpus-coverage"]["steps"]
        if "--check-floor" in step.get("run", "")
    )
    # Judged on the parts that hold the whole tier; every part is held to the model.
    case = floor[floor.index("check=(") : floor.index("esac") + len("esac")]
    require_bash()
    for slice_, check in {
        "": "--check-floor pr",
        "week/4": "--check-floor pr",
        "day/2": "--check-space",
        "2458/3": "--check-space",
    }.items():
        run = subprocess.run(
            [bash_executable(), "-c", case + '\necho "${check[@]}"'],
            env={**os.environ, pr_slice.ENV: slice_},
            capture_output=True,
            text=True,
            check=True,
        )
        assert run.stdout.strip() == check, slice_
    assert '"${check[@]}"' in floor


def test_a_dispatch_can_run_what_the_turns_leave_out() -> None:
    for name, default in {
        "integration.yml": "full",
        "toolchain-canary.yml": "sparse",
    }.items():
        doc = _workflow(name)
        matrix = doc.get("on", doc.get(True))["workflow_dispatch"]["inputs"]["matrix"]
        assert matrix["default"] == default
        assert set(matrix["options"]) == {"full", "sparse"}
        assert "inputs.matrix" in doc["env"]["ABICHECK_TEST_MATRIX"]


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


def test_the_single_tests_of_a_lane_take_turns_when_asked() -> None:
    lane = {
        i.nodeid for i in ITEMS if i.nodeid.startswith("tests/test_a.py::test_short")
    }
    parity = {i.nodeid for i in ITEMS if "test_parity" in i.nodeid}
    parts = [_kept(n, short=True) for n in range(12)]
    assert set.union(*parts) == ALL
    assert all(lane <= _kept(n) for n in range(3))
    # Whole, in one part of three.
    assert sorted(len(lane & part) for part in parts[:3]) == [0, 0, 3]
    assert all(parity <= part for part in parts)
    assert lane <= pr_slice_changed_a(short=True)


def pr_slice_changed_a(**options) -> set[str]:
    return set.intersection(
        *(_kept(n, changed=["tests/test_a.py"], **options) for n in range(3))
    )


def test_only_the_sycl_step_gives_its_single_tests_a_turn() -> None:
    """The Fortran step of that job has one test: a turn would leave it none."""
    import _yaml_fast

    doc = _yaml_fast.safe_load(read_repo_text(REPO_ROOT / ".github/workflows/sycl.yml"))
    (job,) = doc["jobs"].values()
    assert pr_slice.SHORT_TESTS not in {**doc["env"], **job.get("env", {})}
    asking = [s for s in job["steps"] if pr_slice.SHORT_TESTS in s.get("env", {})]
    assert ["--only sycl " in step["run"] for step in asking] == [True]
