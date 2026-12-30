"""A whole-snapshot cache hit reports the identity a cold dump of its own path reports.

The cache keys on the binary's content, so one entry serves every path holding
those bytes. The oracle here is an uncached ``run_dump`` of the path that hit,
not the cache's own helper: the hit must agree with what a cold dump writes.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from abicheck.model import AbiSnapshot
from abicheck.workflows.dump.cache.api import cached_run_dump
from abicheck.workflows.dump.native import run_dump

pytestmark = [
    pytest.mark.usefixtures("persistent_cache"),
    pytest.mark.integration,
    pytest.mark.skipif(shutil.which("cc") is None, reason="needs a C compiler"),
]

_IDENTITY_FIELDS = (
    "library",
    "source_path",
    "source_mtime",
    "source_mtime_epoch",
    "source_size",
)


def _identity(snap: AbiSnapshot) -> dict[str, Any]:
    return {name: getattr(snap, name) for name in _IDENTITY_FIELDS}


def _build_library(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    src = path.parent / f"{path.name}.c"
    src.write_text("int exported_fn(int x) { return x + 1; }\n")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", str(path), str(src)], check=True)
    src.unlink()
    return path


def _alias(kind: str, warm: Path, root: Path) -> Path:
    """A path holding the same bytes as *warm*, reached by one kind of rename."""
    if kind == "same-dir-new-basename":
        alias = warm.parent / "libbaz.so.2"
        shutil.copyfile(warm, alias)
        return alias
    if kind == "other-dir":
        alias = root / "elsewhere" / "libbar.so.1"
        alias.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(warm, alias)
        return alias
    if kind == "symlink":
        link = root / "links" / "libsym.so"
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(warm, link)
        return link
    raise AssertionError(kind)


def check_hit_matches_cold(kind: str, tmp_path: Path) -> None:
    """Warm the cache from one path, hit it through *kind* of rename, compare to cold."""
    warm = _build_library(tmp_path / "warm" / "libfoo.so.1")
    alias = _alias(kind, warm, tmp_path / kind)

    calls: list[Path] = []

    def counting(path: Path, *args: Any, **kwargs: Any) -> AbiSnapshot:
        calls.append(path)
        return run_dump(path, *args, **kwargs)

    cached_run_dump(counting, warm, "elf")
    hit = cached_run_dump(counting, alias, "elf")
    cold = run_dump(alias, "elf")

    assert calls == [warm], "the second call must be served from the cache"
    # Must-not-merge: the hit names the requested path, not the one that populated it.
    assert hit.library == alias.name != warm.name
    assert _identity(hit) == _identity(cold)


@pytest.mark.parametrize("kind", ["same-dir-new-basename", "other-dir", "symlink"])
def test_hit_identity_matches_a_cold_dump_of_the_same_path(
    tmp_path: Path, kind: str
) -> None:
    check_hit_matches_cold(kind, tmp_path)


# ---- facts a dump reads off the path beside the binary's bytes --------------

_STUB_V1 = "def read(size: int) -> bytes: ...\n"
_STUB_V2 = "def read(count: int) -> bytes: ...\n"


def _build_extension(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    src = path.parent / "ext.c"
    src.write_text("void *PyInit_ext(void) { return 0; }\n")
    subprocess.run(["cc", "-shared", "-fPIC", "-o", str(path), str(src)], check=True)
    src.unlink()
    return path


def _python_facts(snap: AbiSnapshot) -> tuple[Any, Any]:
    return snap.python_ext, snap.python_api


#: Where a stub may live relative to the module, spelled by hand.
_STUB_PLACES = ("ext.pyi", "ext-stubs/__init__.pyi", "ext/__init__.pyi")


@pytest.mark.parametrize("place", _STUB_PLACES)
def test_hit_reads_the_stub_beside_the_requested_module(
    tmp_path: Path, place: str
) -> None:
    """Adding, editing, breaking and removing a stub is seen on a warm cache."""
    module = _build_extension(tmp_path / "pkg" / "ext.abi3.so")
    stub = module.parent / place
    stub.parent.mkdir(parents=True, exist_ok=True)
    calls: list[Path] = []

    def counting(path: Path, *args: Any, **kwargs: Any) -> AbiSnapshot:
        calls.append(path)
        return run_dump(path, *args, **kwargs)

    assert cached_run_dump(counting, module, "elf").python_api is None
    for text, names in (
        (_STUB_V1, ["size"]),
        (_STUB_V2, ["count"]),
        ("def read(:\n", None),
    ):
        stub.write_text(text)
        hit = cached_run_dump(counting, module, "elf")
        assert _python_facts(hit) == _python_facts(run_dump(module, "elf"))
        assert hit.python_api is not None
        if names is not None:
            (read,) = hit.python_api.functions.values()
            assert [p.name for p in read.parameters] == names
    stub.unlink()
    assert cached_run_dump(counting, module, "elf").python_api is None
    assert calls == [module], "every later request must be a cache hit"


@pytest.mark.parametrize("name", ["ext.so", "ext.cpython-313-x86_64-linux-gnu.so"])
def test_hit_reads_the_soabi_tag_of_the_requested_name(
    tmp_path: Path, name: str
) -> None:
    """The stable-ABI promise is in the file name, not in the hashed bytes."""
    warm = _build_extension(tmp_path / "ext.abi3.so")
    alias = tmp_path / name
    shutil.copyfile(warm, alias)
    first = cached_run_dump(run_dump, warm, "elf")
    hit = cached_run_dump(run_dump, alias, "elf")
    assert first.python_ext is not None and first.python_ext.limited_api
    assert hit.python_ext is not None and not hit.python_ext.limited_api
    assert _python_facts(hit) == _python_facts(run_dump(alias, "elf"))


@pytest.mark.parametrize(("new_stub", "code"), [(_STUB_V2, 2), (_STUB_V1, 0)])
def test_cli_compare_sees_a_stub_change_beside_an_identical_module(
    tmp_path: Path, new_stub: str, code: int
) -> None:
    """The reported workflow: two dumps of one byte-identical module."""
    from click.testing import CliRunner

    from abicheck.cli import main

    old = _build_extension(tmp_path / "v1" / "ext.abi3.so")
    new = tmp_path / "v2" / "ext.abi3.so"
    new.parent.mkdir()
    shutil.copyfile(old, new)
    (old.parent / "ext.pyi").write_text(_STUB_V1)
    (new.parent / "ext.pyi").write_text(new_stub)
    snaps = []
    for side in (old, new):
        out = tmp_path / f"{side.parent.name}.json"
        result = CliRunner().invoke(main, ["dump", str(side), "-o", str(out)])
        assert result.exit_code == 0, result.output
        snaps.append(str(out))
    assert CliRunner().invoke(main, ["compare", *snaps]).exit_code == code
