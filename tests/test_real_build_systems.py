# SPDX-License-Identifier: Apache-2.0
"""The build-evidence contract, held against real build systems.

Each supported system builds the same small project: a shared library with an
export map and a SONAME, plus a test program with its own flags. The contract
is the same for all of them, so every check runs on every system, through the
public CLI. A system whose tool is not installed is skipped.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not sys.platform.startswith("linux"), reason="the project uses GNU ld options"
    ),
]


@dataclass(frozen=True)
class Project:
    """What one version of the test project is built with."""

    lib_flags: str = "-fshort-enums"
    test_flags: str = "-fno-rtti"
    map_text: str = "{ global: foo_*; local: *; };\n"


def _common(root: Path, project: Project) -> None:
    for name in ("src", "tests", "include"):
        (root / name).mkdir(parents=True)
    (root / "include/foo.h").write_text(
        "#pragma once\nenum Color { RED };\n"
        'extern "C" int foo_a(Color c);\n'
        "#ifdef FOO_BIG\n"
        'extern "C" int foo_big(void);\n'
        "#endif\n"
    )
    (root / "src/foo.cpp").write_text(
        '#include "foo.h"\nint foo_a(Color c) { return c; }\n'
        "#ifdef FOO_BIG\nint foo_big(void) { return 1; }\n#endif\n"
    )
    (root / "tests/t.cpp").write_text("int main() { return 0; }\n")
    (root / "foo.map").write_text(project.map_text)


def _cmake(root: Path, p: Project) -> None:
    (root / "CMakeLists.txt").write_text(
        f"""cmake_minimum_required(VERSION 3.15)
project(foo CXX)
option(BIG "bigger API" OFF)
add_library(foo SHARED src/foo.cpp)
target_include_directories(foo PUBLIC include)
target_compile_options(foo PRIVATE {p.lib_flags})
if(BIG)
  target_compile_definitions(foo PUBLIC FOO_BIG)
endif()
set_target_properties(foo PROPERTIES SOVERSION 3)
target_link_options(foo PRIVATE
  -Wl,--version-script=${{CMAKE_SOURCE_DIR}}/foo.map)
add_executable(t tests/t.cpp)
target_compile_options(t PRIVATE {p.test_flags})
"""
    )


def _meson(root: Path, p: Project) -> None:
    def quoted(flags: str) -> str:
        return ", ".join(f"'{f}'" for f in flags.split())

    (root / "meson_options.txt").write_text(
        "option('big', type: 'boolean', value: false)\n"
    )
    (root / "meson.build").write_text(
        f"""project('foo', 'cpp')
args = [{quoted(p.lib_flags)}]
if get_option('big')
  args += '-DFOO_BIG'
endif
map = meson.current_source_dir() / 'foo.map'
shared_library('foo', 'src/foo.cpp', include_directories: 'include',
  cpp_args: args, soversion: '3', link_args: ['-Wl,--version-script=' + map])
executable('t', 'tests/t.cpp', cpp_args: [{quoted(p.test_flags)}])
"""
    )


def _make(root: Path, p: Project, *, one_step: bool = False) -> None:
    link = "-shared -Wl,--version-script=foo.map -Wl,-soname,libfoo.so.3"
    flags = f"{p.lib_flags} -fPIC $(BIG:1=-DFOO_BIG) -Iinclude"
    lib = (
        f"libfoo.so: src/foo.cpp\n\tg++ {flags} {link} -o $@ src/foo.cpp\n"
        if one_step
        else (
            f"foo.o: src/foo.cpp\n\tg++ {flags} -c src/foo.cpp -o $@\n"
            f"libfoo.so: foo.o\n\tg++ {link} -o $@ foo.o\n"
        )
    )
    (root / "Makefile").write_text(
        f"BIG =\nall: libfoo.so t\n{lib}"
        f"t: tests/t.cpp\n\tg++ {p.test_flags} -o $@ tests/t.cpp\n"
    )


def _make_one_step(root: Path, p: Project) -> None:
    _make(root, p, one_step=True)


def _bazel(root: Path, p: Project) -> None:
    def quoted(flags: str) -> str:
        return ", ".join(f'"{f}"' for f in flags.split())

    (root / "WORKSPACE").write_text("")
    # The last major version whose cc rules need no download.
    (root / ".bazelversion").write_text("7.4.1\n")
    (root / ".bazelrc").write_text("common --noenable_bzlmod --enable_workspace\n")
    (root / "BUILD.bazel").write_text(
        f"""config_setting(name = "big", define_values = {{"big": "1"}})
cc_library(name = "foo_impl", srcs = ["src/foo.cpp"], hdrs = ["include/foo.h"],
  includes = ["include"], copts = [{quoted(p.lib_flags)}],
  defines = select({{":big": ["FOO_BIG"], "//conditions:default": []}}))
cc_shared_library(name = "foo", deps = [":foo_impl"],
  additional_linker_inputs = ["foo.map"],
  user_link_flags = ["-Wl,--version-script=$(location foo.map)",
                     "-Wl,-soname,libfoo.so.3"])
cc_binary(name = "t", srcs = ["tests/t.cpp"], copts = [{quoted(p.test_flags)}])
"""
    )


@dataclass(frozen=True)
class System:
    write: Callable[[Path, Project], None]
    tool: str
    #: ``build.configure_args`` that turns ``FOO_BIG`` on.
    big: str
    #: Whether the system names targets (Make has only output files).
    has_targets: bool = True
    has_toolchain: bool = True
    #: How ``build.targets`` spells the library.
    target: str = "foo"


SYSTEMS = {
    "cmake": System(_cmake, "cmake", "-DBIG=ON"),
    "meson": System(_meson, "meson", "-Dbig=true"),
    "make": System(_make, "make", "BIG=1", False, False, "libfoo.so"),
    "make-one-step": System(_make_one_step, "make", "BIG=1", False, False, "libfoo.so"),
    "bazel": System(_bazel, "bazel", "--define=big=1", True, False, "//:foo"),
}


@pytest.fixture(params=sorted(SYSTEMS))
def system(request: pytest.FixtureRequest, tmp_path: Path) -> System:
    chosen = SYSTEMS[request.param]
    if shutil.which(chosen.tool) is None:
        pytest.skip(f"{chosen.tool} is not installed")
    if chosen.tool == "bazel" and not _has_bazel_7(tmp_path):
        pytest.skip("needs Bazel 7, or bazelisk to fetch it")
    return chosen


def _has_bazel_7(tmp_path: Path) -> bool:
    (tmp_path / ".bazelversion").write_text("7.4.1\n")
    probe = subprocess.run(
        ["bazel", "--version"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=300,
    )
    return probe.returncode == 0 and " 7." in probe.stdout


def _run(argv: list[str], cwd: Path) -> None:
    subprocess.run(argv, cwd=cwd, check=True, capture_output=True, timeout=120)


def _library(root: Path, project: Project) -> Path:
    """The built library, independent of the build system under test."""
    out = root.parent / f"{root.name}-out" / "libfoo.so"
    out.parent.mkdir()
    _run(
        ["g++", *project.lib_flags.split(), "-fPIC", "-shared", "-Iinclude"]
        + ["-Wl,-soname,libfoo.so.3", f"-Wl,--version-script={root / 'foo.map'}"]
        + ["-o", str(out), "src/foo.cpp"],
        root,
    )
    return out


def _dump(
    tmp_path: Path,
    system: System,
    version: str,
    project: Project,
    config: str = "",
    prepare: Callable[[Path], None] | None = None,
) -> tuple[Path, dict, str]:
    root = tmp_path / version / "proj"
    _common(root, project)
    system.write(root, project)
    lib = _library(root, project)
    if prepare is not None:
        prepare(root)
    if config:
        (root / ".abicheck.yml").write_text(config)
    out = tmp_path / f"{version}.json"
    result = CliRunner().invoke(
        main,
        ["dump", str(lib), "-H", str(root / "include/foo.h"), "--sources", str(root)]
        + ["--depth", "build", "-o", str(out)],
    )
    if system.tool == "bazel":
        _run(["bazel", "shutdown"], root)  # one server per checkout otherwise
    assert result.exit_code == 0, result.output
    snapshot = json.loads(out.read_text())
    return out, _find(snapshot, "build_evidence"), result.stdout + result.stderr


def _find(node: object, key: str) -> dict:
    stack = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if isinstance(item.get(key), dict):
                return item[key]
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
    raise AssertionError(f"no {key} in the snapshot")


def _compare(old: Path, new: Path) -> dict[str, list[str]]:
    out = new.with_name("report.json")
    result = CliRunner().invoke(
        main, ["compare", str(old), str(new), "-o", f"json={out}"]
    )
    assert result.exit_code in (0, 1, 2, 4), result.output
    report = json.loads(out.read_text())
    kinds: dict[str, list[str]] = {}
    for change in report["changes"]:
        kinds.setdefault(change["kind"], []).append(change["symbol"])
    kinds["verdict"] = [report["verdict"]]
    return kinds


def _source_names(evidence: dict) -> set[str]:
    return {Path(u["source"]).name for u in evidence["compile_units"]}


def test_collects_units_link_policy_and_targets(tmp_path, system):
    _, ev, _ = _dump(tmp_path, system, "v1", Project())

    assert _source_names(ev) == {"foo.cpp", "t.cpp"}
    library = next(u for u in ev["link_units"] if u["soname"])
    assert library["soname"] == "libfoo.so.3"
    assert library["version_script"].endswith("foo.map")
    assert library["export_map_digest"].startswith("sha256:")
    assert len(ev["library_targets"]) == 1
    if system.has_targets:
        names = {t["name"].rpartition(":")[2] for t in ev["targets"]}
        assert names >= {"foo", "t"}
    if system.has_toolchain:
        assert [t["compiler_id"] for t in ev["toolchains"]]
        assert all(t["version"] for t in ev["toolchains"])


@pytest.mark.parametrize("flag", ["-fno-exceptions", "-fno-sized-deallocation"])
def test_flag_of_a_test_program_is_not_a_risk_to_the_library(tmp_path, system, flag):
    old, _, _ = _dump(tmp_path, system, "v1", Project())
    new, _, _ = _dump(tmp_path, system, "v2", Project(test_flags=f"-fno-rtti {flag}"))

    kinds = _compare(old, new)

    assert kinds["verdict"] in (["COMPATIBLE"], ["NO_CHANGE"])
    # Recorded all the same: the build did change.
    assert kinds["build_context_changed"]


@pytest.mark.parametrize("flag", ["-fno-exceptions", "-fno-sized-deallocation"])
def test_same_flag_on_the_library_is_reported(tmp_path, system, flag):
    old, _, _ = _dump(tmp_path, system, "v1", Project())
    new, _, _ = _dump(
        tmp_path, system, "v2", Project(lib_flags=f"-fshort-enums {flag}")
    )

    assert _compare(old, new)["verdict"] == ["COMPATIBLE_WITH_RISK"]


def test_edited_export_map_is_reported(tmp_path, system):
    old, _, _ = _dump(tmp_path, system, "v1", Project())
    new, _, _ = _dump(
        tmp_path,
        system,
        "v2",
        Project(map_text="{ global: foo_*; bar_*; local: *; };\n"),
    )

    assert _compare(old, new)["link_export_policy_changed"]


def test_unchanged_project_has_no_build_finding(tmp_path, system):
    """Two checkouts of one version differ only in their location."""
    old, _, _ = _dump(tmp_path, system, "v1", Project())
    new, _, _ = _dump(tmp_path, system, "v2", Project())

    assert _compare(old, new) == {"verdict": ["NO_CHANGE"]}


def test_build_targets_scopes_collection(tmp_path, system):
    _, ev, _ = _dump(
        tmp_path, system, "v1", Project(), f"build:\n  targets: ['{system.target}']\n"
    )

    assert _source_names(ev) == {"foo.cpp"}
    assert not any(o["key"].startswith("rtti") for o in ev["build_options"])
    assert ev["target_scope"]["resolved"] == [system.target]


def test_mistyped_target_warns_and_keeps_the_evidence(tmp_path, system):
    config = "build:\n  targets: [fooo]\n"
    if system.tool == "bazel":
        # Bazel scopes the query itself, so the name fails there.
        with pytest.raises(AssertionError, match="no such target '//:fooo'"):
            _dump(tmp_path, system, "v1", Project(), config)
        return
    _, ev, output = _dump(tmp_path, system, "v1", Project(), config)

    assert _source_names(ev) == {"foo.cpp", "t.cpp"}
    assert "build.targets" in output and "fooo" in output


def test_configure_args_reach_the_build(tmp_path, system):
    config = f"build:\n  configure_args: ['{system.big}']\n"
    _, plain, _ = _dump(tmp_path, system, "v1", Project())
    _, big, _ = _dump(tmp_path, system, "v2", Project(), config)

    def defines(ev: dict) -> set[str]:
        return {d for u in ev["compile_units"] for d in u["defines"]}

    assert "FOO_BIG" not in defines(plain)
    assert "FOO_BIG" in defines(big)


def test_unfit_configure_args_stop_the_query(tmp_path, system):
    """An option of another system must not yield a build nobody asked for."""
    with pytest.raises(AssertionError, match="(?s)configure_args.*--frobnicate=1"):
        _dump(
            tmp_path,
            system,
            "v1",
            Project(),
            "build:\n  configure_args: ['--frobnicate=1']\n",
        )


# -- existing build directories ----------------------------------------------


def _configure_cmake(*args: str, build: str = "build") -> Callable[[Path], None]:
    def run(root: Path) -> None:
        _run(["cmake", "-S", ".", "-B", build, *args], root)

    return run


_NINJA = pytest.mark.skipif(
    shutil.which("ninja") is None or shutil.which("cmake") is None,
    reason="needs cmake and ninja",
)
_CMAKE = pytest.mark.skipif(shutil.which("cmake") is None, reason="needs cmake")


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(["-GNinja"], marks=_NINJA, id="ninja-without-compile-db"),
        pytest.param(
            ["-GNinja", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"], marks=_NINJA, id="ninja"
        ),
        pytest.param(
            ["-GUnix Makefiles", "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"],
            marks=_CMAKE,
            id="makefiles",
        ),
    ],
)
def test_reads_an_existing_cmake_build_dir(tmp_path, args):
    """A tree the user configured has no File API reply to help."""
    _, ev, _ = _dump(
        tmp_path,
        SYSTEMS["cmake"],
        "v1",
        Project(),
        prepare=_configure_cmake(*args),
    )

    assert _source_names(ev) == {"foo.cpp", "t.cpp"}
    assert ev["library_targets"] == ["target://foo"]
    library = next(u for u in ev["link_units"] if u["soname"])
    assert library["soname"] == "libfoo.so.3"
    assert library["export_map_digest"]


@_CMAKE
def test_several_build_dirs_are_named(tmp_path):
    def prepare(root: Path) -> None:
        export = "-DCMAKE_EXPORT_COMPILE_COMMANDS=ON"
        _configure_cmake(export, build="build-debug")(root)
        _configure_cmake(export, "-DBIG=ON", build="build-release")(root)

    _, _, output = _dump(tmp_path, SYSTEMS["cmake"], "v1", Project(), prepare=prepare)

    assert "build-debug" in output and "build-release" in output


@pytest.mark.skipif(
    any(shutil.which(t) is None for t in ("autoreconf", "libtoolize", "make")),
    reason="needs autotools",
)
def test_configured_autotools_tree(tmp_path):
    def write(root: Path, p: Project) -> None:
        (root / "configure.ac").write_text(
            "AC_INIT([foo],[1])\nAC_CONFIG_AUX_DIR([aux])\n"
            "AM_INIT_AUTOMAKE([foreign subdir-objects])\nAC_PROG_CXX\nLT_INIT\n"
            "AC_CONFIG_FILES([Makefile])\nAC_OUTPUT\n"
        )
        (root / "Makefile.am").write_text(
            "lib_LTLIBRARIES=libfoo.la\nlibfoo_la_SOURCES=src/foo.cpp\n"
            f"libfoo_la_CXXFLAGS={p.lib_flags} -I$(srcdir)/include\n"
            "libfoo_la_LDFLAGS=-version-info 3:0:0 "
            "-Wl,--version-script=$(srcdir)/foo.map\n"
        )

    def prepare(root: Path) -> None:
        _run(["autoreconf", "-fi"], root)
        _run([os.path.join(".", "configure")], root)

    autotools = System(write, "make", "", has_targets=False)
    _, ev, _ = _dump(tmp_path, autotools, "v1", Project(), prepare=prepare)

    assert "foo.cpp" in _source_names(ev)
    assert any(
        u["export_map_digest"] for u in ev["link_units"] if u.get("export_map_digest")
    )
    assert ev["library_targets"] == ["output://libfoo.la"]
