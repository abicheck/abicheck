# Copyright 2026 Nikolay Petrov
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

"""``--search-path`` is checked where the dependency walk looks for it.

The walk looks inside the sysroot, so a directory that exists only there is a
valid value; requiring it on the host refused the ordinary container-image
case. The oracle is the walk's own answer for the same directory given as
``--ld-library-path``, which was never checked against the host.
"""

from __future__ import annotations

import json
import ntpath
import posixpath
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from click.testing import CliRunner, Result

from abicheck.cli import main
from abicheck.serialization import load_snapshot
from abicheck.workflows import elf_dependency_resolver

#: A path no host is expected to have.
INSIDE = "/opt/abicheck-only-in-root/lib"
#: The same as this host spells it.
SPELLED = str(Path(INSIDE))


def _run(*args: str | Path) -> Result:
    return CliRunner().invoke(main, [str(a) for a in args])


def _image(root: Path, *, with_dir: bool = True) -> Path:
    (root / "usr/bin").mkdir(parents=True)
    (root / "usr/bin/app").write_bytes(b"\x7fELF" + b"\x00" * 60)
    if with_dir:
        (root / INSIDE.lstrip("/")).mkdir(parents=True)
    return root


def _args(command: str, tmp_path: Path, *, in_old: bool, in_new: bool) -> list[str]:
    old = _image(tmp_path / "old", with_dir=in_old)
    if command == "tree":
        return ["deps", "tree", str(old / "usr/bin/app"), "--root", str(old)]
    new = _image(tmp_path / "new", with_dir=in_new)
    roots = ["--root", f"old={old}", "--root", f"new={new}"]
    return ["deps", "compare", "usr/bin/app", *roots]


@pytest.mark.parametrize(
    ("command", "in_old", "in_new"),
    [
        ("tree", True, True),
        ("compare", True, True),
        ("compare", True, False),
        ("compare", False, True),
    ],
)
def test_a_directory_inside_a_root_is_accepted(
    tmp_path: Path, command: str, in_old: bool, in_new: bool
) -> None:
    args = _args(command, tmp_path, in_old=in_old, in_new=in_new)
    result = _run(*args, "--search-path", INSIDE, "--dry-run")
    assert result.exit_code == 0, result.output
    assert SPELLED in result.output


@pytest.mark.parametrize("command", ["tree", "compare"])
def test_a_directory_that_exists_nowhere_is_still_refused(
    tmp_path: Path, command: str
) -> None:
    """Negative control: a mistyped path is not silently searched."""
    args = _args(command, tmp_path, in_old=False, in_new=False)
    result = _run(*args, "--search-path", INSIDE, "--dry-run")
    assert result.exit_code == 64, result.output
    assert repr(SPELLED) in result.output


def test_without_a_root_the_host_is_what_is_checked(tmp_path: Path) -> None:
    app = _image(tmp_path / "r") / "usr/bin/app"
    refused = _run("deps", "tree", app, "--search-path", INSIDE, "--dry-run")
    assert refused.exit_code == 64, refused.output
    accepted = _run("deps", "tree", app, "--search-path", tmp_path, "--dry-run")
    assert accepted.exit_code == 0, accepted.output


_STEPS = ("ld_library_path", "default", "search_path")


@pytest.mark.parametrize(
    ("paths", "prefix", "expected"),
    [
        (ntpath, r"D:\img", r"D:\img\opt\lib"),
        (posixpath, "/img", "/img/opt/lib"),
    ],
)
@pytest.mark.parametrize("step", ["ld_library_path", "default", "search_path"])
def test_every_step_looks_inside_the_root_on_either_host(
    monkeypatch: pytest.MonkeyPatch,
    paths: ModuleType,
    prefix: str,
    expected: str,
    step: str,
) -> None:
    r"""On Windows ``/opt/lib`` is ``\opt\lib``, which used to replace the root."""
    monkeypatch.setattr(
        elf_dependency_resolver, "os", SimpleNamespace(path=paths, sep=paths.sep)
    )
    spelled = paths.normpath("/opt/lib")
    dirs = {s: [spelled] if s == step else [] for s in _STEPS}
    order = elf_dependency_resolver._build_search_order(
        None,
        Path("."),
        [],
        dirs["ld_library_path"],
        dirs["search_path"],
        prefix,
        dirs["default"],
    )
    assert [(paths.normpath(d), reason) for d, reason in order] == [(expected, step)]


# ── the same directory, really searched ──────────────────────────────────────


def _cc(*args: str | Path) -> None:
    subprocess.run(["gcc", *[str(a) for a in args]], check=True)


@pytest.fixture
def linked_image(tmp_path: Path) -> Path:
    """A root whose app needs a library found only in ``INSIDE``."""
    root = tmp_path / "img"
    lib = root / INSIDE.lstrip("/")
    lib.mkdir(parents=True)
    (root / "usr/bin").mkdir(parents=True)
    (tmp_path / "leaf.c").write_text("int leaf(void) { return 1; }\n")
    (tmp_path / "app.c").write_text("int leaf(void);\nint top(void){return leaf();}\n")
    shared = ("-shared", "-fPIC", "-nostdlib")
    _cc(*shared, "-Wl,-soname,libleaf.so.1", "-o", lib / "libleaf.so.1", tmp_path / "leaf.c")  # fmt: skip
    _cc(*shared, "-o", root / "usr/bin/app", tmp_path / "app.c", lib / "libleaf.so.1")
    return root


def _reasons(info: dict[str, object]) -> list[object]:
    nodes = info["nodes"]
    assert isinstance(nodes, list)
    return [n["resolution_reason"] for n in nodes]


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds an ELF image")
def test_the_directory_resolves_what_ld_library_path_resolves(
    linked_image: Path, tmp_path: Path
) -> None:
    app = linked_image / "usr/bin/app"
    outcomes = {}
    for flag in ("--search-path", "--ld-library-path"):
        out = tmp_path / f"r{flag}.json"
        result = _run("deps", "tree", app, "--root", linked_image, flag, INSIDE, "-o", f"json={out}")  # fmt: skip
        doc = json.loads(out.read_text(encoding="utf-8"))
        outcomes[flag] = (result.exit_code, doc["verdict"]["loadability"])
        assert _reasons(doc["baseline_graph"])[1:] == [flag[2:].replace("-", "_")]
    assert outcomes["--search-path"] == outcomes["--ld-library-path"] == (0, "pass")


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds an ELF image")
@pytest.mark.parametrize("route", ["flag", "config"])
@pytest.mark.parametrize("command", ["compare", "dump"])
def test_follow_deps_accepts_a_directory_inside_the_configured_sysroot(
    linked_image: Path, tmp_path: Path, command: str, route: str
) -> None:
    app = linked_image / "usr/bin/app"
    config = tmp_path / "abicheck.yml"
    configured = f"  search_paths: [{INSIDE}]\n" if route == "config" else ""
    config.write_text(
        f"compile: {{sysroot: {linked_image}}}\ndeps:\n  follow: true\n{configured}",
        encoding="utf-8",
    )
    flags = ["--search-path", INSIDE] if route == "flag" else []
    out = tmp_path / "out.json"
    if command == "compare":
        result = _run("compare", app, app, "--config", config, *flags, "-o", f"json={out}")  # fmt: skip
    else:
        result = _run("dump", app, "--config", config, *flags, "-o", out)
    assert result.exit_code in (0, 1), result.output  # 1: no type evidence
    if command == "compare":
        info = json.loads(out.read_text(encoding="utf-8"))["new_dependency_info"]
    else:
        recorded = load_snapshot(out).dependency_info
        assert recorded is not None
        info = {"nodes": recorded.nodes}
    assert "search_path" in _reasons(info)


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds an ELF image")
def test_a_directory_only_on_the_host_is_reported_as_not_searched(
    linked_image: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    host_only = tmp_path / "host-only"
    host_only.mkdir()
    app = linked_image / "usr/bin/app"
    _run("deps", "tree", app, "--root", linked_image, "--search-path", host_only)
    assert any(str(host_only) in r.getMessage() for r in caplog.records)


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="builds an ELF image")
@pytest.mark.parametrize("damaged", ["root", "dependency"])
def test_only_the_named_binary_is_the_user_s_input(
    linked_image: Path, damaged: str
) -> None:
    """An unreadable BINARY is bad input (64); an unreadable library the walk
    found in the image is a failed walk (1)."""
    app = linked_image / "usr/bin/app"
    leaf = linked_image / INSIDE.lstrip("/") / "libleaf.so.1"
    victim = app if damaged == "root" else leaf
    victim.write_bytes(victim.read_bytes()[:500])
    result = _run("deps", "tree", app, "--root", linked_image, "--search-path", INSIDE)
    assert result.exit_code == (64 if damaged == "root" else 1), result.output
    assert "was not read" in result.output
