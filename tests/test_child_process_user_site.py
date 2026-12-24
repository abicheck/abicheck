# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""An isolated abicheck child finds the package wherever the parent found it.

The parent here is a real interpreter whose ``abicheck`` exists only in a
per-user site directory; the oracle is that package's own output.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "abicheck" / "workflows" / "child_process.py"

_PARENT = """
import runpy, subprocess, sys
command = runpy.run_path(sys.argv[1])["abicheck_child_command"]()
sys.exit(subprocess.run([*command, *sys.argv[2:]]).returncode)
"""


def _package(where: Path, marker: str) -> None:
    (where / "abicheck").mkdir(parents=True)
    (where / "abicheck" / "__init__.py").write_text("")
    (where / "abicheck" / "__main__.py").write_text(
        f"import sys\nprint({marker!r}, sys.argv[1:])\nsys.exit(5)\n"
    )


def _user_site(base: Path) -> Path:
    env = {**os.environ, "PYTHONUSERBASE": str(base)}
    code = "import site; print(site.getusersitepackages())"
    out = subprocess.run(
        [sys._base_executable, "-c", code], env=env, capture_output=True, text=True
    )
    return Path(out.stdout.strip())


@pytest.mark.parametrize("via_pth", [False, True], ids=["installed", "editable"])
@pytest.mark.parametrize("args", [["dump", "a b", "--x=1"], []])
def test_child_runs_the_user_site_package(
    tmp_path: Path, via_pth: bool, args: list[str]
) -> None:
    user_site = _user_site(tmp_path / "base")
    user_site.mkdir(parents=True)
    if via_pth:
        _package(tmp_path / "src", "user")
        (user_site / "dev.pth").write_text(f"{tmp_path / 'src'}\n")
    else:
        _package(user_site, "user")
    # Negative control: isolation still holds, so neither of these is run.
    cwd = tmp_path / "cwd"
    _package(cwd, "cwd")
    _package(tmp_path / "pythonpath", "pythonpath")
    result = subprocess.run(
        [sys._base_executable, "-c", _PARENT, str(HELPER), *args],
        cwd=cwd,
        env={
            **os.environ,
            "PYTHONUSERBASE": str(tmp_path / "base"),
            "PYTHONPATH": str(tmp_path / "pythonpath"),
            "PYTHONNOUSERSITE": "",
        },
        capture_output=True,
        text=True,
    )
    assert (result.returncode, result.stdout.strip()) == (5, f"user {args}"), (
        result.stderr
    )
