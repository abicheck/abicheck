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
its third of them (``tests/pytest_pr_slice.py``). Whether they read a workflow, a
script or a test helper is looked up in their own text and imports, so there is
no list to keep; a test that scans every workflow runs when any of them changes.
``ci.yml`` runs this module
with the changed paths on stdin and adds the printed lines to the job's
environment; a push to ``main``, a dispatch and ``ci:full`` run everything.
"""

from __future__ import annotations

import functools
import re
import sys
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

REPO = Path(__file__).resolve().parents[1]

ACTION_TESTS = (
    "tests/test_action_*.py",
    "tests/test_reusable_workflows*.py",
    "tests/test_publish_baseline*.py",
)
_TRIGGERS = re.compile(
    r"actions?(/|\.yml$)"
    r"|\.github/(?!AGENTS\.md$)"
    r"|abicheck/((frontends|report|schemas)/|cli|service|pr_comment|serialization)"
    r"|tests/(conftest\.py$|_|fixtures/|helpers/|test_(action|reusable|publish_baseline))"
    r"|tests/pr_unit_selection\.py$"
    r"|scripts/|pyproject\.toml$|pixi"
)
# These trigger only when the wrappers or their tests name the file: most
# workflows, scripts and test helpers belong to other parts of the repository.
_ONLY_IF_READ = re.compile(r"\.github/workflows/|scripts/|tests/_")
_IMPORT = re.compile(
    r"^\s*(?:from (?:tests|scripts) import (?P<names>[\w, ()]+)"
    r"|(?:from|import) (?:tests\.|scripts\.)?(?P<module>\w+))",
    re.M,
)
# What a scan of every workflow file looks like in a test.
_SCANS_WORKFLOWS = re.compile(
    r"\bworkflow_(?:paths|texts)\(|(?:WORKFLOW\w*|[\"']workflows[\"']\))\.(?:r?glob|iterdir)\("
)

# Of the triggers, what the wrappers are made of: a change here runs all their tests.
_WRAPPERS = re.compile(
    r"actions?(/|\.yml$)|\.github/|abicheck/frontends/action/"
    r"|tests/(conftest\.py$|_(action|workflow|yaml|tmp_tree|abicheck_subprocess)"
    r"|pr_unit_selection\.py$|pytest_pr_slice\.py$)"
)
_TEST_FILE = re.compile(r"tests/[\w/.-]+\.py")


def _action_tests() -> list[Path]:
    return sorted({path for glob in ACTION_TESTS for path in REPO.glob(glob)})


@functools.cache
def _wrapper_texts() -> tuple[str, frozenset[str]]:
    """What the wrappers and their tests say, and the modules they import.

    The imports are followed through ``tests/`` and ``scripts/``.
    """
    texts = [path.read_text(encoding="utf-8") for path in _action_tests()]
    pending = list(texts)
    imported: set[str] = set()
    while pending:
        for match in _IMPORT.finditer(pending.pop()):
            for name in re.findall(r"\w+", match["names"] or match["module"]):
                if name in imported:
                    continue
                imported.add(name)
                for folder in ("tests", "scripts"):
                    file = REPO / folder / f"{name}.py"
                    if file.is_file():
                        pending.append(file.read_text(encoding="utf-8"))
                        if folder == "tests":
                            texts.append(pending[-1])
    wrappers = [REPO / "action.yml"]
    for folder in ("action", "actions"):
        wrappers += [path for path in (REPO / folder).rglob("*") if path.is_file()]
    texts += [path.read_text(encoding="utf-8", errors="replace") for path in wrappers]
    return "\n".join(texts), frozenset(imported)


def _triggers(path: str) -> bool:
    """Whether the wrappers' tests can see a change of *path*."""
    if not _TRIGGERS.match(path):
        return False
    if not _ONLY_IF_READ.match(path):
        return True
    text, imported = _wrapper_texts()
    name = PurePosixPath(path)
    # A name in backquotes is prose, not something the code opens.
    return name.suffix != ".md" and (
        name.stem in imported
        or re.search(rf"(?<![\w`-]){re.escape(name.name)}(?![\w-])", text) is not None
    )


def ignored(changed: Iterable[str]) -> tuple[str, ...]:
    """The test files a pull request changing *changed* need not run."""
    paths = [path for path in changed if path]
    # An empty list means the diff could not be read: run everything.
    if not paths or any(map(_triggers, paths)):
        return ()
    workflows = any(path.startswith(".github/workflows/") for path in paths)
    return tuple(
        path.relative_to(REPO).as_posix()
        for path in _action_tests()
        if not (workflows and _SCANS_WORKFLOWS.search(path.read_text(encoding="utf-8")))
    )


def sliced(changed: Iterable[str]) -> bool:
    """Whether one part of the wrappers' tests is enough for *changed*."""
    hits = [path for path in changed if _triggers(path)]
    return bool(hits) and not any(_WRAPPERS.match(path) for path in hits)


def environment(changed: Iterable[str]) -> list[str]:
    """The ``NAME=value`` lines the pull request's test jobs run with."""
    paths = list(changed)
    options = " ".join(f"--ignore={file}" for file in ignored(paths))
    tests = " ".join(path for path in paths if _TEST_FILE.fullmatch(path))
    return [
        f"PYTEST_ADDOPTS={options}",
        f"ABICHECK_SLICE_ACTION_TESTS={int(sliced(paths))}",
        f"ABICHECK_TEST_CHANGED={tests}",
    ]


if __name__ == "__main__":
    print("\n".join(environment(sys.stdin.read().splitlines())))
