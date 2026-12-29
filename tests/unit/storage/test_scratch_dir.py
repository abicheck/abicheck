# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""A scratch directory outlives its process only until the next run."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not sys.platform.startswith(("linux", "darwin")), reason="needs fcntl.flock"
)

_HOLD = """
import sys, time
from abicheck.storage.scratch_dir import process_scratch_dir
path = process_scratch_dir()
(path / "ast.json").write_bytes(b"x" * 4096)
print(path, flush=True)
{then}
"""


def _start(temp: Path, then: str) -> tuple[subprocess.Popen[str], Path]:
    child = subprocess.Popen(
        [sys.executable, "-c", _HOLD.format(then=then)],
        env={**os.environ, "TMPDIR": str(temp)},
        stdout=subprocess.PIPE,
        text=True,
    )
    assert child.stdout is not None
    return child, Path(child.stdout.readline().strip())


def _age(path: Path) -> None:
    """Past the grace period in which a new directory is left alone."""
    long_ago = time.time() - 3600
    os.utime(path, (long_ago, long_ago))


@pytest.fixture
def owner(tmp_path: Path) -> Iterator[tuple[subprocess.Popen[str], Path]]:
    child, path = _start(tmp_path, "time.sleep(60)")
    yield child, path
    if child.poll() is None:
        child.kill()
    child.wait()


def _run_once(temp: Path) -> Path:
    child, path = _start(temp, "")
    assert child.wait(timeout=60) == 0
    return path


@pytest.mark.parametrize("signame", ["SIGKILL", "SIGTERM"])
def test_the_next_run_removes_what_a_killed_one_left(
    owner: tuple[subprocess.Popen[str], Path], tmp_path: Path, signame: str
) -> None:
    child, path = owner
    child.send_signal(getattr(signal, signame))
    child.wait()
    assert (path / "ast.json").is_file()  # nothing ran on the way out
    _age(path)
    assert not _run_once(tmp_path).exists()  # a clean run removes its own
    assert not path.exists()


def test_a_live_runs_directory_is_left_alone(
    owner: tuple[subprocess.Popen[str], Path], tmp_path: Path
) -> None:
    _, path = owner
    _age(path)
    _run_once(tmp_path)
    assert (path / "ast.json").is_file()


def test_a_link_and_a_foreign_directory_are_left_alone(tmp_path: Path) -> None:
    kept = tmp_path / "kept"
    kept.mkdir()
    (kept / "lock").touch()
    (kept / "data").touch()
    link = tmp_path / "abicheck-scratch-link"
    link.symlink_to(kept)
    unlocked = tmp_path / "abicheck-scratch-nolock"
    unlocked.mkdir()
    for path in (kept, unlocked):
        _age(path)
    _run_once(tmp_path)
    assert (kept / "data").exists() and link.is_symlink() and unlocked.is_dir()
