"""The ordinary integration lane and the complete-matrix lane are disjoint."""

from __future__ import annotations

import shlex
from pathlib import Path

from scripts.verify import STEPS
from tests import plan_abiforge_matrices as plan
from tests.pytest_shards import load_weights


def test_selects_changed_campaign_and_its_importers(tmp_path: Path) -> None:
    sources = {
        "tests/test_first.py": (
            "from abiforge.run import first\n"
            "@pytest.mark.abiforge_full\n"
            "def test_first(): pass\n"
        ),
        "tests/test_second.py": (
            "@pytest.mark.abiforge_full('abiforge.run.second')\n"
            "def test_second(): pass\n"
        ),
        "tests/test_ordinary.py": "from abiforge.run import first\n",
        "abiforge/run/first.py": "from . import shared\nfrom .deleted import x\n",
        "abiforge/run/second.py": "from abiforge.run.shared import x\n",
        "abiforge/run/shared.py": "x = 0\n",
    }
    for filename, source in sources.items():
        path = tmp_path / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)

    first = ["tests/test_first.py"]
    second = ["tests/test_second.py"]
    assert plan.select(tmp_path, {"abiforge/run/first.py"}) == first
    assert plan.select(tmp_path, {"abiforge/run/deleted.py"}) == first
    assert plan.select(tmp_path, {"abiforge/run/second.py"}) == second
    assert plan.select(tmp_path, {"tests/test_second.py"}) == second
    assert plan.select(tmp_path, {"abiforge/run/shared.py"}) == first + second
    assert (
        plan.select(tmp_path, {"abicheck/compare.py", "tests/test_ordinary.py"}) == []
    )
    assert plan.select(tmp_path, {"tests/conftest.py"}) == first + second
    assert plan.select(tmp_path, None) == first + second

    # A pull request without `ci:full` runs a campaign only with its own test.
    changed = {"tests/conftest.py", "abiforge/run/shared.py", "tests/test_second.py"}
    assert plan.select_changed_tests(tmp_path, changed) == second
    assert plan.select_changed_tests(tmp_path, {"tests/test_ordinary.py"}) == []


def test_series_plans_all_full_matrices_once() -> None:
    files = plan.select(plan.ROOT, None)
    assert {
        "tests/test_clang_layout_options.py",
        "tests/test_compiler_format_warnings.py",
        "tests/test_compiler_lto.py",
    } <= set(files)
    matrix = plan.matrix(files, load_weights(plan.WEIGHTS))["include"]
    assert (
        sorted(path for shard in matrix for path in shlex.split(shard["tests"]))
        == files
    )
    assert plan.matrix([], {}) == {"include": []}


def test_verify_selectors_keep_only_ordinary_cases_in_integration() -> None:
    steps = {step.name: step.cmd for step in STEPS}
    ordinary = steps["integration"]
    full = steps["abiforge-matrices"]
    assert "not abiforge_full" in ordinary[ordinary.index("-m") + 1]
    assert full[full.index("-m") + 1] == "integration and abiforge_full"
