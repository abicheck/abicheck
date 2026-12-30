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
"""By default a run keeps nothing, and that changes no answer (ADR-100)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.extract.cache_input_digest import (
    content_tree_digest,
    file_digest,
    root_digest,
)
from abicheck.serialization import load_snapshot
from abicheck.storage.ast_cache_location import backend_cache_dir
from abicheck.storage.persistent_cache import PERSISTENT_CACHE_ENV, run_cache_base
from abicheck.workflows.dump.cache import store
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.parametrize("raw", [None, "", "0", "false", " No ", "OFF", "perhaps"])
def test_a_run_without_a_cache_uses_no_directory_of_the_user(
    raw: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("XDG_CACHE_HOME", str(home))
    monkeypatch.delenv(PERSISTENT_CACHE_ENV, raising=False)
    if raw is not None:
        monkeypatch.setenv(PERSISTENT_CACHE_ENV, raw)
    base = run_cache_base()
    assert base is not None
    assert backend_cache_dir("clang").is_relative_to(base)
    assert store._get_cache_dir().is_relative_to(base)
    assert not store._write_enabled()
    assert not home.exists()


@pytest.mark.parametrize("raw", ["1", "true", " Yes ", "ON"])
def test_the_cache_persists_when_turned_on(
    raw: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv(PERSISTENT_CACHE_ENV, raw)
    assert run_cache_base() is None
    assert backend_cache_dir("clang").is_relative_to(tmp_path)
    assert store._write_enabled()


def test_a_directory_shared_by_one_runs_processes_is_still_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(PERSISTENT_CACHE_ENV, "0")
    monkeypatch.setenv("ABICHECK_TEMPORARY_SNAPSHOT_DIR", str(tmp_path))
    assert store._get_cache_dir() == tmp_path
    assert store._write_enabled()


@pytest.mark.parametrize("digest", [root_digest, content_tree_digest])
def test_a_root_is_not_read_and_an_edit_under_it_is_still_seen(
    digest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(PERSISTENT_CACHE_ENV, "0")
    header = tmp_path / "a.h"
    header.write_text("int a;\n")
    (tmp_path / "sub").mkdir()
    read: list[str] = []
    monkeypatch.setattr(
        "abicheck.extract.cache_input_digest.file_digest",
        lambda path: read.append(str(path)) or file_digest(path),
    )
    seen = [digest(tmp_path)]
    assert digest(tmp_path) == seen[0]
    edits = [
        lambda: header.write_text("int b;\n\n"),  # another size
        lambda: os.utime(header, ns=(1, 1)),
        lambda: (tmp_path / "sub" / "b.h").write_text(""),
        header.unlink,
    ]
    for edit in edits:
        edit()
        seen.append(digest(tmp_path))
    assert len(set(seen)) == len(edits) + 1
    assert read == []


@pytest.mark.integration
@pytest.mark.skipif(sys.platform == "win32", reason="ELF fixture")
def test_a_dump_records_the_same_and_leaves_nothing(tmp_path: Path) -> None:
    if shutil.which("g++") is None or shutil.which("castxml") is None:
        pytest.skip("needs g++ and castxml")
    include = tmp_path / "include"
    include.mkdir()
    (include / "a.hpp").write_text(
        "#include <vector>\nstruct A { std::vector<int> v; int f(); };\n"
    )
    (tmp_path / "a.cpp").write_text('#include "a.hpp"\nint A::f() { return 1; }\n')
    library = tmp_path / "liba.so"
    subprocess.run(
        ["g++", "-shared", "-fPIC", f"-I{include}", "a.cpp", "-o", str(library)],
        cwd=tmp_path,
        check=True,
    )
    snapshots = []
    for switch in ({}, {PERSISTENT_CACHE_ENV: "1"}):
        run = tmp_path / str(len(switch))
        (run / "tmp").mkdir(parents=True)
        out = run / "out.json"
        command = ["dump", str(library), "-H", str(include), "-o", str(out)]
        subprocess.run(
            abicheck_command(*command),
            env={
                **{k: v for k, v in os.environ.items() if k != PERSISTENT_CACHE_ENV},
                **switch,
                "XDG_CACHE_HOME": str(run / "cache"),
                "TMPDIR": str(run / "tmp"),
            },
            check=True,
            capture_output=True,
        )
        assert list((run / "tmp").iterdir()) == []
        snapshots.append(load_snapshot(out))
    assert not (tmp_path / "0" / "cache").exists()
    assert (tmp_path / "1" / "cache").exists()
    without, with_cache = (snapshot.declarations for snapshot in snapshots)
    assert without.functions and without.types
    assert without == with_cache


def test_a_lookup_that_can_find_nothing_needs_no_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dump without headers works where no temporary directory is writable."""

    def refuse() -> Path:
        raise FileNotFoundError("No usable temporary directory")

    monkeypatch.setattr(store, "_CACHE_DIR", None)
    monkeypatch.setattr("abicheck.storage.persistent_cache.process_scratch_dir", refuse)
    assert store._lookup_key("key", tmp_path / "liba.so") is None


@pytest.mark.parametrize("digest", [root_digest, content_tree_digest])
def test_a_directory_shared_with_other_processes_is_keyed_by_content(
    digest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(PERSISTENT_CACHE_ENV, "0")
    monkeypatch.setenv("ABICHECK_TEMPORARY_SNAPSHOT_DIR", str(tmp_path / "shared"))
    for name, text in (("one", "int a;\n"), ("two", "int a;\n"), ("three", "int b;\n")):
        (tmp_path / name).mkdir()
        (tmp_path / name / "a.h").write_text(text)
        os.utime(tmp_path / name / "a.h", ns=(1, 1))
    one, two, three = (digest(tmp_path / name) for name in ("one", "two", "three"))
    assert one == two != three


def test_the_commands_of_one_run_share_a_parse(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A client matrix gives its commands one directory and no more."""
    monkeypatch.setenv(PERSISTENT_CACHE_ENV, "0")
    monkeypatch.setenv("ABICHECK_TEMPORARY_SNAPSHOT_DIR", str(tmp_path))
    assert backend_cache_dir("castxml").is_relative_to(tmp_path)


def test_an_unusable_run_directory_is_not_replaced_by_a_lasting_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from abicheck.storage import ast_cache_location

    monkeypatch.setenv("TMPDIR", str(tmp_path))
    (tmp_path / "file").write_text("")
    monkeypatch.setattr(
        ast_cache_location, "run_cache_base", lambda: tmp_path / "file" / "cache"
    )
    with pytest.raises(OSError):
        backend_cache_dir("clang")
    assert [p.name for p in tmp_path.iterdir()] == ["file"]
