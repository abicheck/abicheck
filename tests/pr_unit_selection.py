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
"""Which unit tests a pull request can leave to the push on ``main``.

The tests of the Action's bash wrappers and reusable workflows are over a third
of the unit suite's time. They check the wrappers, the Action frontend and the
report they read, so a pull request touching none of those cannot change their
result except through the CLI, which the rest of the suite covers. One that
changes only what they read through the CLI (a report, a schema, a script) runs
its third of them (``tests/pytest_pr_slice.py``). ``ci.yml`` runs this module
with the changed paths on stdin and adds the printed lines to the job's
environment; a push to ``main``, a dispatch and ``ci:full`` run everything.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable

ACTION_TESTS = (
    "tests/test_action_*.py",
    "tests/test_reusable_workflows*.py",
    "tests/test_publish_baseline*.py",
)
# Workflow files that only this repository's own CI uses.
_OWN_CI = (
    "abiforge-matrices|clang-latest|compatibility-assurance|examples-validation"
    "|formal-lean|formal-tla|integration|linux-l2-calibration|macos|native-gcc|performance|sycl"
)
_TRIGGERS = re.compile(
    r"actions?(/|\.yml$)"
    rf"|\.github/(?!AGENTS\.md$|workflows/({_OWN_CI})\.yml$)"
    r"|abicheck/((frontends|report|schemas)/|cli|service|pr_comment|serialization)"
    r"|tests/(conftest\.py$|_|fixtures/|helpers/|test_(action|reusable|publish_baseline))"
    r"|tests/pr_unit_selection\.py$"
    r"|scripts/|pyproject\.toml$|pixi"
)

# Of these, what the wrappers are made of: a change here runs all their tests.
_WRAPPERS = re.compile(
    r"actions?(/|\.yml$)|\.github/|abicheck/(frontends/action/|pr_comment)"
    r"|tests/(conftest\.py$|_(action|workflow|yaml|tmp_tree|abicheck_subprocess)"
    r"|pr_unit_selection\.py$|pytest_pr_slice\.py$)"
)
_TEST_FILE = re.compile(r"tests/[\w/.-]+\.py")


def ignored(changed: Iterable[str]) -> tuple[str, ...]:
    """The test globs a pull request changing *changed* need not run."""
    paths = [path for path in changed if path]
    # An empty list means the diff could not be read: run everything.
    if not paths or any(_TRIGGERS.match(path) for path in paths):
        return ()
    return ACTION_TESTS


def sliced(changed: Iterable[str]) -> bool:
    """Whether one part of the wrappers' tests is enough for *changed*."""
    hits = [path for path in changed if _TRIGGERS.match(path)]
    return bool(hits) and not any(_WRAPPERS.match(path) for path in hits)


def environment(changed: Iterable[str]) -> list[str]:
    """The ``NAME=value`` lines the pull request's test jobs run with."""
    paths = list(changed)
    options = " ".join(f"--ignore-glob={glob}" for glob in ignored(paths))
    tests = " ".join(path for path in paths if _TEST_FILE.fullmatch(path))
    return [
        f"PYTEST_ADDOPTS={options}",
        f"ABICHECK_SLICE_ACTION_TESTS={int(sliced(paths))}",
        f"ABICHECK_TEST_CHANGED={tests}",
    ]


if __name__ == "__main__":
    print("\n".join(environment(sys.stdin.read().splitlines())))
