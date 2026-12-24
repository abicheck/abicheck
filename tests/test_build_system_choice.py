# SPDX-License-Identifier: Apache-2.0
"""``build.system`` picks the build system abicheck queries.

The key was parsed, validated and documented, then handed to an adapter that
never read it, so a tree with a CMake and a Make build was always queried with
CMake. The oracle here is the argv the run executes, recorded at the one
subprocess seam, and the marker files each case writes itself.
"""

from __future__ import annotations

import itertools
import subprocess
from pathlib import Path

import pytest

from abicheck.buildsource import build_query
from abicheck.buildsource.build_config import BuildConfig, load_build_config
from abicheck.buildsource.inline import collect_inline_pack

#: Marker file and the program its query runs, written out rather than imported.
_FILE = {
    "cmake": "CMakeLists.txt",
    "bazel": "WORKSPACE",
    "meson": "meson.build",
    "make": "Makefile",
}
#: What ``auto`` picks, most specific first.
_ORDER = ("cmake", "bazel", "meson", "make")


@pytest.fixture
def ran(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Programs the inferred query executes; each one fails harmlessly."""
    programs: list[str] = []

    def run(cmd, system, *a, **k):  # noqa: ANN001, ANN002, ANN003, ANN202
        programs.append(Path(cmd[0]).name)
        return subprocess.CompletedProcess(cmd, 1, "", "stub")

    monkeypatch.setattr(build_query, "_run_query_process", run)
    monkeypatch.setattr(
        build_query, "_resolve_inferred_make_launcher", lambda which, extractors: "make"
    )
    monkeypatch.setattr(build_query, "_resolve_query_launcher", lambda *a: True)
    return programs


def _tree(root: Path, systems: tuple[str, ...]) -> Path:
    for s in systems:
        (root / _FILE[s]).write_text("\n")
    return root


def _collect(tree: Path, system: str):  # noqa: ANN202
    return collect_inline_pack(
        sources=tree,
        build_info=None,
        build_config=BuildConfig(system=system),
        layers=("L3",),
    )


@pytest.mark.parametrize("stated", [*_ORDER, "auto", "MAKE"])
@pytest.mark.parametrize(
    "present",
    [c for n in range(1, 5) for c in itertools.combinations(_ORDER, n)],
    ids="+".join,
)
def test_the_stated_system_is_the_one_queried(
    tmp_path: Path, ran: list[str], present: tuple[str, ...], stated: str
) -> None:
    _collect(_tree(tmp_path, present), stated)
    if stated == "auto":
        assert ran == [next(s for s in _ORDER if s in present)]
    else:
        # Never another system: a stated name is not a hint to fall back from.
        assert ran == ([stated.lower()] if stated.lower() in present else [])


@pytest.mark.parametrize(
    ("stated", "present", "says"),
    [
        ("make", ("cmake",), "Makefile"),
        ("cmake", ("make", "bazel"), "CMakeLists.txt"),
        ("meson", ("make",), "meson.build"),
        ("scons", ("make",), "no query for"),
        ("ninja", ("cmake",), "no query for"),
    ],
)
def test_a_system_that_cannot_be_queried_says_why(
    tmp_path: Path, ran: list[str], stated: str, present: tuple[str, ...], says: str
) -> None:
    pack = _collect(_tree(tmp_path, present), stated)
    assert ran == []
    assert pack is not None, "the reason must survive into the report"
    l3 = next(c for c in pack.manifest.coverage if c.layer == "L3_build")
    assert str(l3.status) == "partial"
    assert stated in l3.detail and says in l3.detail


def test_an_existing_compile_db_is_used_whatever_the_system(
    tmp_path: Path, ran: list[str]
) -> None:
    """The key selects abicheck's own query, never overrides build output."""
    (_tree(tmp_path, ("cmake", "make")) / "compile_commands.json").write_text(
        '[{"directory": ".", "file": "a.c", "arguments": ["cc", "-c", "a.c"]}]'
    )
    pack = _collect(tmp_path, "make")
    assert ran == []
    assert pack is not None and pack.build_evidence is not None
    assert len(pack.build_evidence.compile_units) == 1


def test_the_config_file_reaches_the_choice(tmp_path: Path, ran: list[str]) -> None:
    cfg = tmp_path / "ci.yml"
    cfg.write_text("build:\n  system: make\n")
    collect_inline_pack(
        sources=_tree(tmp_path, ("cmake", "make")),
        build_info=None,
        build_config=load_build_config(cfg),
        layers=("L3",),
    )
    assert ran == ["make"]
