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


_POOLS = {
    "release members": """
from abicheck.workflows.keyed_process_pool import run_keyed_in_processes
paths = run_keyed_in_processes(["a", "b", "c"], where, max_workers=2, on_error=repr)
""",
    "comparison sides": """
from abicheck.workflows.side_isolation import run_isolated
paths = run_isolated([lambda: where("a"), lambda: where("b")], concurrent=True)
""",
    "source replay workers": """
import multiprocessing
multiprocessing.set_start_method("fork")
from abicheck.buildsource.source_replay_pool import _extract_cache_misses
paths = _extract_cache_misses(where, ["a", "b", "c"], 2, use_process_pool=True)
""",
}


@pytest.mark.skipif(sys.platform != "linux", reason="abicheck forks on Linux only")
@pytest.mark.parametrize("pool", _POOLS)
def test_forked_workers_share_the_directory_of_their_parent(
    pool: str, tmp_path: Path
) -> None:
    """Without it each parses the same headers again and leaves its files."""
    script = f"""
import os
from abicheck.storage.scratch_dir import process_scratch_dir
def where(_key):
    return os.getpid(), str(process_scratch_dir())
{_POOLS[pool]}
assert all(pid != os.getpid() for pid, _ in paths), paths
print(len(paths), *{{*(path for _, path in paths), str(process_scratch_dir())}})
"""
    done = subprocess.run(
        [sys.executable, "-c", script],
        env={**os.environ, "TMPDIR": str(tmp_path), "ABICHECK_SIDE_PROCESSES": "1"},
        capture_output=True,
        text=True,
        check=True,
    )
    count, *paths = done.stdout.split()
    assert int(count) >= 2
    assert len(paths) == 1 and Path(paths[0]).parent == tmp_path
    assert list(tmp_path.iterdir()) == []
