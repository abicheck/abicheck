# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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

"""A ``.pyi`` stub is the contract of a CPython extension in every format.

A PE or Mach-O dump without headers did not record its file's path, so the
stub beside a ``.pyd`` was never looked for: a removed internal helper read as
a break and a changed public signature as no change. ELF is the control. The
expected answers follow from what ``import`` can reach.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from abicheck.cli import main

_STUB = "def read(size: int) -> bytes: ...\n"
_RENAMED = "def read(count: int) -> bytes: ...\n"
_INIT = "void *PyInit_ext(void) { return 0; }\n"
_HELPER = "int helper(int x) { return x; }\n"

#: (compiler, module file name). ``cc``/``gcc`` writes the host's own format:
#: ELF on Linux, Mach-O on macOS, PE on Windows.
_BUILDS = {
    "host": (("gcc", "cc"), "ext.so"),
    "pe-cross": (("x86_64-w64-mingw32-gcc",), "ext.pyd"),
}


def _module(side: Path, build: str, source: str, stub: str) -> Path:
    names, filename = _BUILDS[build]
    compiler = next(filter(None, map(shutil.which, names)), None)
    if compiler is None:
        pytest.skip(f"none of {names} installed")
    side.mkdir()
    unit = side / "ext.c"
    unit.write_text(source, encoding="utf-8")
    out = side / filename
    subprocess.run([compiler, "-shared", str(unit), "-o", str(out)], check=True)
    unit.unlink()
    (side / "ext.pyi").write_text(stub, encoding="utf-8")
    return out


def _changes(tmp_path: Path, old: Path, new: Path) -> list[dict[str, Any]]:
    report = tmp_path / "r.json"
    result = CliRunner().invoke(
        main, ["compare", str(old), str(new), "-o", f"json={report}"]
    )
    assert report.exists(), result.output
    changes = json.loads(report.read_text(encoding="utf-8"))["changes"]
    assert isinstance(changes, list)
    return changes


@pytest.mark.integration
@pytest.mark.parametrize("build", _BUILDS)
def test_a_removed_internal_helper_is_not_a_break(tmp_path: Path, build: str) -> None:
    old = _module(tmp_path / "v1", build, _HELPER + _INIT, _STUB)
    new = _module(tmp_path / "v2", build, _INIT, _STUB)
    broken = [c["kind"] for c in _changes(tmp_path, old, new) if c["severity"] == "breaking"]  # fmt: skip
    assert broken == []


@pytest.mark.integration
@pytest.mark.parametrize("build", _BUILDS)
def test_a_changed_stub_is_reported(tmp_path: Path, build: str) -> None:
    old = _module(tmp_path / "v1", build, _INIT, _STUB)
    new = _module(tmp_path / "v2", build, _INIT, _RENAMED)
    kinds = {c["kind"] for c in _changes(tmp_path, old, new)}
    assert "python_api_parameter_renamed" in kinds


@pytest.mark.integration
@pytest.mark.parametrize("build", _BUILDS)
def test_a_lost_module_init_is_still_a_break(tmp_path: Path, build: str) -> None:
    """Negative control: the stub does not hide what the interpreter loads."""
    old = _module(tmp_path / "v1", build, _HELPER + _INIT, _STUB)
    new = _module(tmp_path / "v2", build, _HELPER, _STUB)
    broken = {c["symbol"] for c in _changes(tmp_path, old, new) if c["severity"] == "breaking"}  # fmt: skip
    assert "PyInit_ext" in broken
