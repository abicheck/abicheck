# SPDX-License-Identifier: Apache-2.0
"""The Action's helper commands start without the comparison engine.

One Action step starts ``python -m abicheck.frontends.action.cli`` a dozen
times, so what the module imports is paid a dozen times.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

#: Packages only a command that renders a report or reads a binary needs.
_ENGINE = (
    "abicheck.checker",
    "abicheck.buildsource",
    "abicheck.extract.headers",
    "abicheck.pr_comment_render",
    "abicheck.workflows.extraction",
)


def _loaded(module: str) -> set[str]:
    code = f"import sys, {module}; print('\\n'.join(sys.modules))"
    run = subprocess.run(
        [sys.executable, "-c", code], text=True, capture_output=True, check=True
    )
    return {
        name
        for name in run.stdout.split()
        if any(name == p or name.startswith(f"{p}.") for p in _ENGINE)
    }


def test_the_helper_cli_does_not_import_the_engine() -> None:
    assert _loaded("abicheck.frontends.action.cli") == set()


@pytest.mark.parametrize(
    "module", ["abicheck.checker", "abicheck.workflows.extraction"]
)
def test_the_engine_is_recognised_when_loaded(module: str) -> None:
    assert _loaded(module)
