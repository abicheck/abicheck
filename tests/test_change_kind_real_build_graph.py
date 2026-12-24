# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Change kinds that need the build graph, from builds CMake and Ninja made.

Each case configures and builds two source trees and compares them with
``--build-info`` naming the build directory, as a CI job does.
"""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from tests._real_builds import Tree, case, check, compare_pair, require, run_compare

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF libraries"),
]

#: These follow from the build graph, so an unrelated pair must not carry them.
GRAPH_KINDS = {
    "build_context_changed",
    "build_option_reaches_public_symbol",
    "generated_file_dependency_unstable",
    "generated_header_reaches_public_api",
    "header_parse_context_drift",
    "include_graph_public_header_drift",
    "target_dependency_added",
}

HEADER = "#pragma once\nint area(int side);\n"
SOURCE = '#include "area.h"\nint area(int side) { return side * side; }\n'
ARGS = (
    "-H",
    "old={old}/include",
    "-H",
    "new={new}/include",
    "--build-info",
    "old={old}/build",
    "--build-info",
    "new={new}/build",
    "--sources",
    "old={old}",
    "--sources",
    "new={new}",
    "--depth",
    "source",
)
NEEDS = ("cmake", "ninja", "clang++")


def cmake(
    *,
    files: dict[str, str] | None = None,
    headers: str = "include/area.h",
    extra: str = "",
    configure: str = "",
    query: bool = True,
) -> Tree:
    """A shared library whose public headers are a CMake header file set."""
    lists = (
        "cmake_minimum_required(VERSION 3.23)\n"
        "project(area LANGUAGES CXX)\n"
        "add_library(area SHARED area.cpp)\n"
        "target_sources(area PUBLIC FILE_SET HEADERS\n"
        "  BASE_DIRS include ${CMAKE_CURRENT_BINARY_DIR}/generated\n"
        f"  FILES {headers})\n"
        f"{extra}"
    )
    tree = {"CMakeLists.txt": lists, "area.cpp": SOURCE, "include/area.h": HEADER}
    if query:
        tree["build/.cmake/api/v1/query/codemodel-v2"] = ""
    return Tree(
        {**tree, **(files or {})},
        (
            "cmake -S . -B build -G Ninja -DCMAKE_CXX_COMPILER=clang++ "
            f"-DCMAKE_BUILD_TYPE=Debug -DCMAKE_EXPORT_COMPILE_COMMANDS=ON {configure}",
            "cmake --build build",
        ),
    )


LIMITS = {
    "include/limits.h": "#pragma once\n#define AREA_MAX 100\n",
}
TWO_HEADERS = "include/area.h include/limits.h"
GENERATED = (
    "add_custom_command(OUTPUT ${CMAKE_CURRENT_BINARY_DIR}/generated/config.h\n"
    "  COMMAND ${CMAKE_COMMAND} -E copy ${CMAKE_CURRENT_SOURCE_DIR}/config.in\n"
    "          ${CMAKE_CURRENT_BINARY_DIR}/generated/config.h\n"
    "  DEPENDS config.in)\n"
)
CONFIGURED = {
    "config.in": "#pragma once\n#define AREA_CONFIGURED 1\n",
    "area.cpp": '#include "config.h"\n' + SOURCE,
}
PUBLIC_CONFIG = "include/area.h ${CMAKE_CURRENT_BINARY_DIR}/generated/config.h"
PRIVATE_CONFIG = (
    "target_sources(area PRIVATE ${CMAKE_CURRENT_BINARY_DIR}/generated/config.h)\n"
)
#: The object reads gen.h, and nothing tells Ninja that gen.h must come first.
NINJA = """
rule gen
  command = cp $in $out
rule cc
  command = clang++ -g -fPIC -Iinclude -I. -MD -MF $out.d -c $in -o $out
  depfile = $out.d
  deps = gcc
rule link
  command = clang++ -shared $in -o $out
build gen.h: gen gen.in
build area.o: cc area.cpp {order}
build l.so: link area.o
"""


def ninja(order: str) -> Tree:
    source = '#include "area.h"\n#include "gen.h"\nint area(int s) { return s * K; }\n'
    unit = {
        "directory": ".",
        "file": "area.cpp",
        "output": "area.o",
        "command": "clang++ -g -fPIC -Iinclude -I. -c area.cpp -o area.o",
    }
    files = {
        "build.ninja": NINJA.format(order=order),
        "area.cpp": source,
        "gen.in": "#define K 2\n",
        "include/area.h": HEADER,
        "compile_commands.json": json.dumps([unit]),
    }
    return Tree(files, ("ninja gen.h", "ninja l.so"))


CASES = [
    case(
        "include_graph_public_header_drift",
        old=cmake(files=LIMITS, headers=TWO_HEADERS),
        new=cmake(
            files={**LIMITS, "area.cpp": '#include "limits.h"\n' + SOURCE},
            headers=TWO_HEADERS,
        ),
        artifact="build/libarea.so",
        args=ARGS,
        needs=NEEDS,
    ),
    case(
        "build_option_reaches_public_symbol",
        old=cmake(),
        new=cmake(extra="target_compile_options(area PRIVATE -fshort-enums)\n"),
        artifact="build/libarea.so",
        args=ARGS,
        needs=NEEDS,
    ),
    case(
        "generated_header_reaches_public_api",
        old=cmake(files=CONFIGURED, extra=GENERATED + PRIVATE_CONFIG),
        new=cmake(files=CONFIGURED, headers=PUBLIC_CONFIG, extra=GENERATED),
        artifact="build/libarea.so",
        args=ARGS,
        needs=NEEDS,
    ),
    case(
        "build_context_changed",
        old=cmake(extra="target_compile_options(area PRIVATE -O1)\n"),
        new=cmake(extra="target_compile_options(area PRIVATE -O2)\n"),
        artifact="build/libarea.so",
        args=ARGS,
        needs=NEEDS,
    ),
    case(
        "generated_file_dependency_unstable",
        old=ninja("|| gen.h"),
        new=ninja(""),
        args=(
            "-H",
            "old={old}/include",
            "-H",
            "new={new}/include",
            "--build-info",
            "old={old}",
            "--build-info",
            "new={new}",
        ),
        needs=("ninja", "clang++"),
    ),
]


@pytest.mark.parametrize(("kinds", "pair"), CASES)
def test_the_pair_reports_the_change(
    kinds: tuple[str, ...], pair: Any, tmp_path: Path
) -> None:
    check(compare_pair(pair, tmp_path), kinds)


def _bazel_side(root: Path, *flags: str) -> list[str]:
    """A library whose source reaches the public header through a private one."""
    argv = ["clang++", "-g", "-fPIC", "-Iinclude", *flags, "-c", "a.cpp", "-o", "a.o"]
    action = {
        "targetId": 1,
        "mnemonic": "CppCompile",
        "arguments": argv,
        "inputDepSetIds": [1],
        "outputIds": [2],
        "primaryOutputId": 2,
    }
    graph = {
        "artifacts": [{"id": i, "pathFragmentId": i} for i in (1, 2)],
        "pathFragments": [{"id": 1, "label": "a.cpp"}, {"id": 2, "label": "a.o"}],
        "targets": [{"id": 1, "label": "//:area"}],
        "depSetOfFiles": [{"id": 1, "directArtifactIds": [1]}],
        "actions": [action],
    }
    Tree(
        {
            "include/area.h": HEADER,
            "impl.h": '#include "area.h"\n',
            "a.cpp": SOURCE.replace("area.h", "impl.h"),
            "aquery.json": json.dumps(graph),
        },
        (" ".join(argv), "clang++ -shared -o l.so a.o"),
    ).build(root)
    return ["-H", f"{root.name}={root}/include"] + [
        "--build-info",
        f"{root.name}={root}/aquery.json",
    ]


def test_headers_no_bazel_action_includes_are_parsed_without_its_flags(
    tmp_path: Path,
) -> None:
    require("clang++")
    args = [str(tmp_path / side / "l.so") for side in ("old", "new")]
    for side in ("old", "new"):
        (tmp_path / side).mkdir()
        args += _bazel_side(tmp_path / side, "-fshort-enums")
    report = run_compare(args)
    assert "header_parse_context_drift" in {c["kind"] for c in report["changes"]}
    check(report, ())


def _reported(report: dict[str, Any]) -> set[str]:
    return {c["kind"] for c in report["changes"]} & GRAPH_KINDS


@pytest.mark.parametrize(
    "configure", ["", "-DCMAKE_CXX_STANDARD=20"], ids=["default", "cxx20"]
)
def test_two_checkouts_of_one_project_report_nothing_from_the_graph(
    tmp_path: Path, configure: str
) -> None:
    tree = cmake(
        files=CONFIGURED,
        headers=PUBLIC_CONFIG,
        extra=GENERATED,
        configure=configure,
    )
    pair = case(old=tree, new=tree, artifact="build/libarea.so", args=ARGS, id="same")
    require(*NEEDS)
    assert _reported(compare_pair(pair.values[1], tmp_path)) == set()


def test_a_baseline_without_target_data_does_not_make_every_header_new(
    tmp_path: Path,
) -> None:
    """Only the new build answered the File API query."""
    require(*NEEDS)
    settings: dict[str, Any] = {
        "files": {**CONFIGURED, "side.cpp": "int side() { return 4; }\n"},
        "headers": PUBLIC_CONFIG,
        "extra": GENERATED
        + "add_library(side SHARED side.cpp)\n"
        + "target_link_libraries(area PRIVATE side)\n",
    }
    pair = case(
        old=cmake(**settings, query=False),
        new=cmake(**settings),
        artifact="build/libarea.so",
        args=ARGS,
        id="asymmetric",
    )
    assert _reported(compare_pair(pair.values[1], tmp_path)) == set()


def _built_elsewhere(tree: Tree) -> Tree:
    """*tree* built where abicheck does not look for a build directory."""
    configure, build = tree.commands
    return Tree(
        tree.files,
        (
            configure.replace("-B build", "-B work/area"),
            build.replace("--build build", "--build work/area"),
            "rm work/area/compile_commands.json",
        ),
    )


def test_the_inferred_cmake_query_reads_the_target_graph(tmp_path: Path) -> None:
    """No build directory is named, so abicheck configures the source itself."""
    require(*NEEDS)
    pair = case(
        old=cmake(files=LIMITS, headers=TWO_HEADERS, query=False),
        new=cmake(
            files={**LIMITS, "area.cpp": '#include "limits.h"\n' + SOURCE},
            headers=TWO_HEADERS,
            query=False,
        ),
        artifact="work/area/libarea.so",
        args=tuple(a for a in ARGS if "/build" not in a and a != "--build-info"),
        id="inferred",
    ).values[1]
    pair = replace(pair, old=_built_elsewhere(pair.old), new=_built_elsewhere(pair.new))
    report = compare_pair(pair, tmp_path)
    assert "include_graph_public_header_drift" in _reported(report)
