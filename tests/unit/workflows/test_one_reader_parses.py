# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""What a dump builds from its headers is stored where another can read it."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.storage.persistent_cache import (
    PERSISTENT_CACHE_ENV,
    later_reader_possible,
    one_reader_scope,
)

_COMPARE = """
import json, sys
from contextlib import nullcontext
from pathlib import Path
from abicheck.service import run_compare
from abicheck.storage.ast_cache_location import backend_cache_dir
from abicheck.storage.header_ast_cache import ast_acquisition_scope
from abicheck.storage.header_observation_cache import _CACHE_BACKEND
old, new, old_headers, new_headers, release = sys.argv[1:]
with ast_acquisition_scope() if release == "1" else nullcontext():
    result = run_compare(
        Path(old), Path(new),
        old_headers=[Path(old_headers)], new_headers=[Path(new_headers)],
        frontend="castxml",
    ).diff
stored = len(list(backend_cache_dir(_CACHE_BACKEND).glob("*.pickle")))
print(json.dumps([stored, sorted([c.kind.value, c.symbol] for c in result.changes)]))
"""


def _library(root: Path, parameter: str) -> tuple[Path, Path]:
    include = root / "include"
    include.mkdir(parents=True)
    (include / "a.hpp").write_text(f"struct A {{ int v; int f({parameter}); }};\n")
    (root / "a.cpp").write_text(
        f'#include "a.hpp"\nint A::f({parameter}) {{ return 1; }}\n'
    )
    library = root / "liba.so"
    subprocess.run(
        ["g++", "-shared", "-fPIC", f"-I{include}", str(root / "a.cpp"), "-o", library],
        check=True,
    )
    return library, include


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF fixture")
@pytest.mark.parametrize("forked", ["1", "0"])
def test_a_pair_stores_no_observation_that_nobody_reads(
    tmp_path: Path, forked: str
) -> None:
    if shutil.which("g++") is None or shutil.which("castxml") is None:
        pytest.skip("needs g++ and castxml")
    old, old_include = _library(tmp_path / "old", "int")
    new, new_include = _library(tmp_path / "new", "long")

    def compare(
        new_headers: Path, *, release: bool = False, keep: bool = False
    ) -> tuple[int, list[list[str]]]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("ABICHECK_")}
        env["XDG_CACHE_HOME"] = str(tmp_path / "cache")
        env["ABICHECK_SIDE_PROCESSES"] = forked
        env[PERSISTENT_CACHE_ENV] = "1" if keep else "0"
        done = subprocess.run(
            [sys.executable, "-c", _COMPARE]
            + [str(p) for p in (old, new, old_include, new_headers)]
            + [str(int(release))],
            env=env,
            check=True,
            capture_output=True,
            text=True,
        )
        stored, changes = json.loads(done.stdout.splitlines()[-1])
        return stored, changes

    alone = compare(new_include)
    assert alone[0] == 0 and alone[1]
    assert compare(old_include)[0] == 1  # the other side reads it
    assert compare(new_include, release=True) == (2, alone[1])  # the next member
    assert compare(new_include, keep=True) == (2, alone[1])  # the next run


@pytest.mark.parametrize("one_reader", [False, True])
@pytest.mark.parametrize("kept", ["", "switch", "directory"])
def test_only_an_unshared_pair_of_one_process_has_no_later_reader(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, one_reader: bool, kept: str
) -> None:
    monkeypatch.delenv(PERSISTENT_CACHE_ENV, raising=False)
    monkeypatch.delenv("ABICHECK_TEMPORARY_SNAPSHOT_DIR", raising=False)
    if kept == "switch":
        monkeypatch.setenv(PERSISTENT_CACHE_ENV, "1")
    elif kept == "directory":
        monkeypatch.setenv("ABICHECK_TEMPORARY_SNAPSHOT_DIR", str(tmp_path))
    with one_reader_scope(one_reader):
        assert later_reader_possible() is (bool(kept) or not one_reader)
    assert later_reader_possible()
