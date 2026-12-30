# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""A cached snapshot of a Python module follows the files around the binary.

The whole-snapshot cache is keyed by the binary's bytes. The module's ABI tag
comes from its file name and its Python API from the ``.pyi`` beside it, so a
hit must describe the module as it stands now. The oracle is the same dump with
an empty cache.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from abicheck.cli import main
from abicheck.workflows.dump.cache import store

pytestmark = [
    pytest.mark.usefixtures("persistent_cache"),
    pytest.mark.integration,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("gcc") is None,
        reason="builds an ELF module with gcc",
    ),
]

_NAME = "m.cpython-313-x86_64-linux-gnu.so"
_SOURCE = (
    "void *PyModule_Create2(void *, int);\n"
    "void *PyInit_m(void) { return PyModule_Create2(0, 1013); }\n"
)


def _python_facts(
    module: Path, cache: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Any, Any]:
    monkeypatch.setattr(store, "_CACHE_DIR", cache)
    out = module.parent / "dump.abi.json"
    result = CliRunner().invoke(main, ["dump", str(module), "-o", str(out)])
    assert result.exit_code == 0, result.output
    written = json.loads(out.read_text(encoding="utf-8"))
    snapshot = written["sections"]["declarations"]["payload"]
    return snapshot.get("python_ext"), snapshot.get("python_api")


def _stub(text: str | None) -> Callable[[Path], Path]:
    def change(module: Path) -> Path:
        stub = module.parent / "m.pyi"
        if text is None:
            stub.unlink()
        else:
            stub.write_text(text, encoding="utf-8")
        return module

    return change


def _rename(name: str) -> Callable[[Path], Path]:
    return lambda module: module.rename(module.parent / name)


@pytest.mark.parametrize(
    "change",
    [
        _stub("def a(x, y): ...\n"),
        _stub("class C: ...\n"),
        _stub("def a(:\n"),
        _stub(None),
        _rename("m.abi3.so"),
        _rename("m.cpython-313t-x86_64-linux-gnu.so"),
        _rename("m.cp311-abi3-linux_x86_64.so"),
    ],
    ids=["edited", "replaced", "invalid", "removed", "abi3", "no-gil", "floor"],
)
def test_a_cached_module_reads_its_stub_and_name_again(
    change: Callable[[Path], Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = tmp_path / _NAME
    (tmp_path / "m.c").write_text(_SOURCE, encoding="utf-8")
    (tmp_path / "m.pyi").write_text("def a(x): ...\n", encoding="utf-8")
    command = ["gcc", "-shared", "-fPIC", str(tmp_path / "m.c"), "-o", str(module)]
    subprocess.run(command, check=True, timeout=60)

    before = _python_facts(module, tmp_path / "warm", monkeypatch)
    module = change(module)
    cached = _python_facts(module, tmp_path / "warm", monkeypatch)
    fresh = _python_facts(module, tmp_path / "empty", monkeypatch)

    assert fresh != before
    assert cached == fresh
