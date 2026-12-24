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
"""A pull request skips the Action wrapper tests only when it cannot affect them."""

from __future__ import annotations

import re
import shlex

import pytest
from _workflow_files import REPO_ROOT, read_repo_text

from tests.pr_unit_selection import ACTION_TESTS, environment, ignored, sliced


@pytest.mark.parametrize(
    "path",
    [
        "action.yml",
        "action/run.sh",
        "actions/check-target/action.yml",
        "abicheck/frontends/action/cli.py",
        "abicheck/frontends/cli/main.py",
        "abicheck/report/document.py",
        "abicheck/schemas/compare_report.schema.json",
        "abicheck/serialization.py",
        ".github/workflows/check-project.yml",
        ".github/workflows/ci.yml",
        ".github/workflows/a-new-workflow.yml",
        ".github/actions/setup-castxml/action.yml",
        "tests/conftest.py",
        "tests/_workflow_exec.py",
        "tests/test_action_config_overlay.py",
        "scripts/gen_action_cli_surface.py",
        "pyproject.toml",
    ],
)
def test_a_change_the_wrappers_depend_on_runs_their_tests(path: str) -> None:
    assert ignored([path]) == ()
    assert ignored(["docs/index.md", path, "abicheck/compare/engine.py"]) == ()


@pytest.mark.parametrize(
    "paths",
    [
        ["abicheck/compare/types.py", "abicheck/extract/headers/base.py"],
        ["abiforge/operators.py", "formal/lean/AbiLean.lean"],
        [".github/workflows/formal-lean.yml", ".github/AGENTS.md"],
        ["tests/test_diff_types.py", "changelog.d/x.md", "docs/index.md"],
    ],
)
def test_a_change_they_cannot_see_leaves_them_to_main(paths: list[str]) -> None:
    assert ignored(paths) == ACTION_TESTS


@pytest.mark.parametrize(
    ("path", "part"),
    [
        ("action/run.sh", False),
        ("abicheck/frontends/action/cli.py", False),
        (".github/workflows/check-project.yml", False),
        ("tests/_workflow_exec.py", False),
        ("abicheck/report/document.py", True),
        ("abicheck/frontends/cli/main.py", True),
        ("scripts/verify.py", True),
        ("tests/_detector_mutations.py", True),
        # Not a trigger: the tests do not run at all.
        ("abicheck/compare/engine.py", False),
    ],
)
def test_a_part_of_the_wrapper_tests_is_enough_for(path: str, part: bool) -> None:
    assert sliced([path, "docs/index.md"]) is part
    assert not sliced([path, "action/run.sh"])


def test_the_environment_lists_the_changed_test_files_only() -> None:
    lines = environment(
        ["tests/test_x.py", "abicheck/a.py", '"tests/test_\\n.py"', "tests/a b.py"]
    )
    assert lines[-1] == "ABICHECK_TEST_CHANGED=tests/test_x.py"
    assert lines[1] == "ABICHECK_SLICE_ACTION_TESTS=0"
    assert environment([]) == [
        "PYTEST_ADDOPTS=",
        "ABICHECK_SLICE_ACTION_TESTS=0",
        "ABICHECK_TEST_CHANGED=",
    ]


def test_an_unreadable_diff_runs_everything() -> None:
    assert ignored([]) == ignored([""]) == ()


def test_every_file_the_action_tests_import_is_a_trigger_or_core() -> None:
    """Their direct imports of shared test helpers must all be triggers."""
    helpers = set()
    for glob in ACTION_TESTS:
        files = list(REPO_ROOT.glob(glob))
        assert files, glob
        for file in files:
            helpers |= set(
                re.findall(
                    r"^(?:from|import) (?:tests\.)?(_\w+)", read_repo_text(file), re.M
                )
            )
    assert helpers - {"__future__"}
    for name in helpers - {"__future__"}:
        assert ignored([f"tests/{name}.py"]) == (), name


@pytest.mark.parametrize("job", ["unit-tests", "slow-tests"])
def test_only_a_pull_request_without_the_label_is_narrowed(job: str) -> None:
    import _yaml_fast

    steps = _yaml_fast.safe_load(
        read_repo_text(REPO_ROOT / ".github/workflows/ci.yml")
    )["jobs"][job]["steps"]
    (step,) = [
        s for s in steps if "tests/pr_unit_selection.py" in str(s.get("run", ""))
    ]
    assert "github.event_name == 'pull_request'" in step["if"]
    assert "!contains(" in step["if"] and "'ci:full'" in step["if"]
    checkout = next(s for s in steps if "actions/checkout" in s.get("uses", ""))
    # The merge commit and its first parent, the base branch.
    assert checkout["with"]["fetch-depth"] == 2
    assert "HEAD^1" in " ".join(shlex.split(step["run"]))
