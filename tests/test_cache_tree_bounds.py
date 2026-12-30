# SPDX-License-Identifier: Apache-2.0
"""A cache key never walks a running system's root (``--sysroot /``).

Computing the key hashed every file under the sysroot, so ``/`` meant reading
``/proc`` until a file in it blocked. Refusing to digest is only right if
nothing is cached then: the other half of these tests edits a file the key did
not see and requires a fresh dump.

The oracle is what the key code opens and lists, seen from outside through an
audit hook, and the number of real dumps.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

import abicheck.workflows.dump.cache.store as dump_cache_store
from abicheck.compile_context import CompileContext
from abicheck.extract import cache_input_digest, cache_tree_bounds
from abicheck.extract.cache_dep_manifest import ParseDeps, depfile_args
from abicheck.model import AbiSnapshot
from abicheck.workflows.dump.cache.api import cached_run_dump
from tests._abicheck_subprocess import abicheck_command

#: What a stored entry does, so the store is kept (it is off by default).
pytestmark = pytest.mark.usefixtures("persistent_cache")

linux = pytest.mark.skipif(sys.platform != "linux", reason="needs /proc")

_VIRTUAL = ("/proc/", "/sys/", "/dev/")
_seen: list[str] | None = None
_hooked = False


def _audit(event: str, args: tuple[object, ...]) -> None:
    if _seen is not None and event in ("open", "os.scandir") and args:
        _seen.append(str(args[0]))


@pytest.fixture
def touched() -> Iterator[list[str]]:
    """Every path opened or listed during the test."""
    global _seen, _hooked
    if not _hooked:
        sys.addaudithook(_audit)  # cannot be removed; idle outside this fixture
        _hooked = True
    _seen = []
    yield _seen
    _seen = None


def _snapshot(*_a: object, **_k: object) -> AbiSnapshot:
    return AbiSnapshot(library="lib.so", version="1.0")


def _dumps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, edit: Path, **kw) -> int:  # noqa: ANN003
    """How many real dumps two identical requests and one after *edit* take."""
    monkeypatch.setattr(dump_cache_store, "_CACHE_DIR", tmp_path / "cache")
    binary = tmp_path / "lib.so"
    binary.write_bytes(b"ELF fake content")
    calls: list[int] = []

    def run(*a: object, **k: object) -> AbiSnapshot:
        calls.append(1)
        return _snapshot()

    includes = kw.pop("includes", [])

    def go() -> None:
        cached_run_dump(run, binary, "elf", [], includes, "1.0", "c++", **kw)

    go()
    go()
    edit.write_text(edit.read_text() + "int added;\n")
    go()
    return len(calls)


@linux
@pytest.mark.parametrize("root", ["/", "//", "/usr/..", "/proc/self/root", "/proc"])
@pytest.mark.parametrize("option", ["sysroot", "token", "-I", "CPATH"])
def test_a_system_root_is_not_walked_and_nothing_is_cached(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    touched: list[str],
    root: str,
    option: str,
) -> None:
    kw: dict[str, object] = {}
    if option == "sysroot":
        kw["compile"] = CompileContext(sysroot=Path(root))
    elif option == "token":
        kw["compile"] = CompileContext(gcc_option_tokens=(f"-isysroot{root}",))
    elif option == "-I":
        kw["includes"] = [Path(root)]
    else:
        monkeypatch.setenv("CPATH", root)
    edit = tmp_path / "seen_by_no_key.h"
    edit.write_text("int y;\n")
    if option == "CPATH":
        from abicheck.workflows.dump.cache.key import _cache_key

        extra = cache_input_digest.env_include_material()
        assert _cache_key(edit, [], [], "1", "c++", extra=extra) == ""
    else:
        assert _dumps(tmp_path, monkeypatch, edit, **kw) == 3
    own = {"/proc/self/mountinfo"}
    assert "/" not in touched
    assert not [p for p in touched if p.startswith(_VIRTUAL) and p not in own]


def test_a_tree_over_the_limit_is_left_alone_and_never_served_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "inc"
    for i in range(12):
        (root / f"d{i % 4}").mkdir(parents=True, exist_ok=True)
        (root / f"d{i % 4}/h{i}.h").write_text("int x;\n")
    cc = CompileContext(sysroot=root)
    target = root / "d3/h11.h"
    # At the limit the ordinary contract holds: one dump, a hit, one after the edit.
    monkeypatch.setattr(cache_tree_bounds, "MAX_TREE_FILES", 12)
    assert _dumps(tmp_path, monkeypatch, target, compile=cc) == 2
    monkeypatch.setattr(cache_tree_bounds, "MAX_TREE_FILES", 11)
    assert _dumps(tmp_path, monkeypatch, target, compile=cc) == 3


def test_the_listing_stops_at_the_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, touched: list[str]
) -> None:
    for i in range(200):
        (tmp_path / f"d{i:03}").mkdir()
        (tmp_path / f"d{i:03}/a.h").write_text("")
    monkeypatch.setattr(cache_tree_bounds, "MAX_TREE_FILES", 50)
    touched.clear()
    assert cache_input_digest.root_digest(tmp_path) == cache_tree_bounds.UNDIGESTED
    assert len([p for p in touched if p.startswith(str(tmp_path / "d"))]) <= 50


def test_which_mounts_make_a_live_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A chroot is one because of what is mounted in it, not by its name."""
    real = Path(os.path.realpath(tmp_path))
    monkeypatch.setattr(
        cache_tree_bounds, "_virtual_mount_points", lambda: [str(real / "ch root/proc")]
    )
    live = cache_tree_bounds.is_live_system_root
    for rel in ("ch root", "ch root/proc", "ch root/proc/1", "."):
        assert live(tmp_path / rel), rel
    for rel in ("ch root/usr/include", "ch root/process", "ch", "other"):
        assert not live(tmp_path / rel), rel


@linux
def test_mount_points_are_read_with_their_escapes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    table = tmp_path / "mountinfo"
    table.write_text(
        "22 1 0:21 / /srv/a\\040b/proc rw,nosuid shared:5 - proc proc rw\n"
        "23 1 8:1 / /srv/disk rw - ext4 /dev/sda1 rw\n"
        "24 1 0:22 / /srv/x/sys rw master:1 shared:2 - sysfs sysfs rw\n"
        "malformed\n"
    )
    import builtins

    real_open = builtins.open
    monkeypatch.setattr(
        builtins,
        "open",
        lambda p, *a, **k: real_open(
            table if p == "/proc/self/mountinfo" else p, *a, **k
        ),
    )
    assert cache_tree_bounds._virtual_mount_points() == ["/srv/a b/proc", "/srv/x/sys"]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs a FIFO")
def test_a_non_regular_file_is_not_opened(tmp_path: Path, touched: list[str]) -> None:
    fifo = tmp_path / "pipe"
    os.mkfifo(fifo)
    assert cache_input_digest.file_digest(fifo) == "nonregular"
    assert str(fifo) not in touched


@pytest.mark.parametrize("limit", [1, 50])
def test_a_parse_with_an_undigested_root_leaves_no_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, limit: int
) -> None:
    """Even with a complete depfile: abicheck also reads headers itself."""
    root = tmp_path / "inc"
    root.mkdir()
    for name in "abc":
        (root / f"{name}.h").write_text("int x;\n")
        os.utime(root / f"{name}.h", (1, 1))
    monkeypatch.setattr(cache_tree_bounds, "MAX_TREE_FILES", limit)
    deps = ParseDeps(project_roots=[root])
    try:
        args = deps.args()
        assert args == depfile_args(deps.depfile)
        deps.depfile.write_text(f"x.o: {root / 'a.h'}\n")
        deps.started_ns *= 2
        manifest = deps.manifest(search_dirs=(), exclude=lambda _p: False)
    finally:
        deps.close()
    assert (manifest is None) is (limit == 1)


@linux
@pytest.mark.integration
@pytest.mark.parametrize("flag", ["--set=compile.sysroot=/", "-I/"])
def test_dump_with_a_system_root_finishes(tmp_path: Path, flag: str) -> None:
    if shutil.which("gcc") is None:
        pytest.skip("needs gcc")
    (tmp_path / "a.h").write_text("int f(int);\n")
    (tmp_path / "a.c").write_text('#include "a.h"\nint f(int x) { return x; }\n')
    subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", "-o", "liba.so", "a.c"],
        cwd=tmp_path,
        check=True,
    )
    proc = subprocess.Popen(
        abicheck_command("dump", "liba.so", "-H", "a.h", flag, "-o", "s.json"),
        cwd=tmp_path,
        env={**os.environ, "XDG_CACHE_HOME": str(tmp_path / "cache")},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    timer = threading.Timer(90, proc.kill)
    timer.start()
    try:
        out, _ = proc.communicate()
    finally:
        timer.cancel()
    assert proc.returncode == 0, out
    assert '"f"' in (tmp_path / "s.json").read_text()
