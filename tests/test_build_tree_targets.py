# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""What a build directory adds to its compile database, without running tools."""

from __future__ import annotations

import json
import posixpath
import subprocess
from pathlib import Path
from typing import Any

import pytest

from abicheck.buildsource.adapters import ninja as ninja_module
from abicheck.buildsource.build_diff import diff_build_evidence
from abicheck.buildsource.build_evidence import (
    BuildEvidence,
    CompileUnit,
    Generator,
    Target,
)
from abicheck.buildsource.build_tree_facts import (
    _join,
    _rooted,
    enrich_from_build_tree,
)
from abicheck.buildsource.model import ExtractorRecord
from abicheck.buildsource.redaction import DEFAULT_REDACTION
from abicheck.buildsource.source_abi import SourceAbiTu
from abicheck.buildsource.source_graph_build import build_source_graph
from abicheck.buildsource.source_graph_findings import diff_source_graph_findings
from abicheck.buildsource.target_scope import library_target


def _target(name: str, type_: str, sources: list[Any], **more: Any) -> dict[str, Any]:
    return {
        "name": name,
        "type": type_,
        "sources": sources,
        "fileSets": [{"type": "HEADERS", "visibility": "PUBLIC"}],
        **more,
    }


def _reply(source: Path, build: Path, targets: list[dict[str, Any]]) -> None:
    reply = build / ".cmake/api/v1/reply"
    reply.mkdir(parents=True)
    refs = []
    for target in targets:
        (reply / f"{target['name']}.json").write_text(json.dumps(target))
        refs.append({"jsonFile": f"{target['name']}.json"})
    model = {
        "paths": {"source": source.as_posix(), "build": build.as_posix()},
        "configurations": [{"targets": refs}],
    }
    (reply / "codemodel.json").write_text(json.dumps(model))
    index = {
        "cmake": {"version": {"string": "3.28"}, "generator": {"name": "Ninja"}},
        "objects": [{"kind": "codemodel", "jsonFile": "codemodel.json"}],
    }
    (reply / "index-1.json").write_text(json.dumps(index))


def _unit(source: Path, build: Path, name: str, output: str) -> CompileUnit:
    return CompileUnit(
        id=f"cu://{output}",
        # As the compile database adapter records them.
        source=DEFAULT_REDACTION.path((source / name).as_posix()),
        output=output,
        directory=DEFAULT_REDACTION.path(build.as_posix()),
        argv=["c++", "-c", name],
    )


def _collect(
    root: Path, build_name: str, targets: list[dict[str, Any]], units: dict[str, str]
) -> BuildEvidence:
    build = root / build_name
    _reply(root, build, targets)
    ev = BuildEvidence(
        compile_units=[_unit(root, build, src, out) for out, src in units.items()]
    )
    records: list[ExtractorRecord] = []
    enrich_from_build_tree(build, ev, records, allow_tools=False)
    assert [r.name for r in records] == ["build_tree"]
    return ev


def test_a_source_in_two_targets_belongs_to_the_one_that_built_the_object(
    tmp_path: Path,
) -> None:
    ev = _collect(
        tmp_path,
        "b",
        [
            _target("shared", "SHARED_LIBRARY", [{"path": "a.cpp"}, {"path": "s.cpp"}]),
            _target("static", "STATIC_LIBRARY", [{"path": "a.cpp"}]),
        ],
        {
            "CMakeFiles/shared.dir/a.cpp.o": "a.cpp",
            "CMakeFiles/static.dir/a.cpp.o": "a.cpp",
            "CMakeFiles/shared.dir/s.cpp.o": "s.cpp",
            "elsewhere/a.o": "a.cpp",
            "elsewhere/unknown.o": "unknown.cpp",
        },
    )
    assert [u.target_id for u in ev.compile_units] == [
        "target://shared",
        "target://static",
        "target://shared",
        "",
        "",
    ]


@pytest.mark.parametrize("source_form", ["absolute", "relative"])
@pytest.mark.parametrize(
    ("root", "build"),
    [
        ("/work/p", "/work/p/b"),
        ("/work/p", "/work/b"),
        ("~/p", "~/p/b"),
        ("~/p", "~/b"),
        ("C:/work/p", "C:/work/p/b"),
        ("C:/work/p", "D:/b"),
    ],
)
def test_a_unit_finds_its_target_wherever_the_project_lies(
    root: str, build: str, source_form: str
) -> None:
    """``~`` is a home directory after redaction, ``C:`` a Windows drive."""
    same_drive = root.split("/")[0] == build.split("/")[0]
    if source_form == "relative" and same_drive:
        source = posixpath.relpath(f"{root}/src/a.cpp", build)
    else:
        source = f"{root}/src/a.cpp"
    unit = CompileUnit(id="cu://a", source=source, output="a.o", directory=build)
    target = Target(
        id="target://t", name="t", source_files=_rooted(["src/a.cpp"], root)
    )
    _join(
        Path(build),
        BuildEvidence(compile_units=[unit]),
        BuildEvidence(targets=[target]),
    )
    assert unit.target_id == "target://t"


def test_a_utility_target_is_neither_a_target_nor_a_dependency(tmp_path: Path) -> None:
    deps = [{"id": "codegen::@1"}, {"id": "base::@1"}]
    ev = _collect(
        tmp_path,
        "b",
        [
            _target("area", "SHARED_LIBRARY", [{"path": "a.cpp"}], dependencies=deps),
            _target("base", "STATIC_LIBRARY", []),
            _target("codegen", "UTILITY", []),
        ],
        {"a.o": "a.cpp"},
    )
    assert [t.name for t in ev.targets] == ["area", "base"]
    assert ev.targets[0].dependencies == ["target://base"]


@pytest.mark.parametrize("text", ["", "[]", "{", '{"objects": 3}', '{"cmake": []}'])
def test_a_damaged_reply_leaves_the_compile_database_usable(
    tmp_path: Path, text: str
) -> None:
    build = tmp_path / "b"
    _reply(tmp_path, build, [])
    (build / ".cmake/api/v1/reply/index-1.json").write_text(text)
    ev = BuildEvidence(compile_units=[_unit(tmp_path, build, "a.cpp", "a.o")])
    enrich_from_build_tree(build, ev, [], allow_tools=False)
    assert (len(ev.compile_units), ev.targets) == (1, [])


def _with_headers(root: Path, build: str, *, generated: bool) -> BuildEvidence:
    header = {
        "path": f"{build}/config.h" if generated else "include/config.h",
        "fileSetIndex": 0,
        "isGenerated": generated,
    }
    return _collect(
        root,
        build,
        [_target("area", "SHARED_LIBRARY", [{"path": "a.cpp"}, header])],
        {"a.o": "a.cpp"},
    )


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [(True, True, []), (False, True, ["build:config.h"]), (True, False, [])],
)
def test_generated_headers_compare_by_project_path(
    tmp_path: Path, old: bool, new: bool, expected: list[str]
) -> None:
    """Two checkouts, and two build directory names, of one project."""
    sides = [
        build_source_graph(_with_headers(tmp_path / "v1", "build", generated=old)),
        build_source_graph(_with_headers(tmp_path / "x/v2", "out", generated=new)),
    ]
    assert [c.symbol for c in diff_source_graph_findings(*sides)] == expected


@pytest.mark.parametrize("stored_flag", [True, False])
def test_a_side_that_names_no_targets_proves_nothing_about_them(
    tmp_path: Path, stored_flag: bool
) -> None:
    unit = _unit(tmp_path, tmp_path, "a.cpp", "a.o")
    old = build_source_graph(BuildEvidence(compile_units=[unit]))
    # Graphs stored by earlier versions claim the pass ran either way.
    old.extractor_passes["build_targets"] = stored_flag
    ev = _with_headers(tmp_path / "new", "b", generated=True)
    ev.targets[0].dependencies.append("target://base")
    assert diff_source_graph_findings(old, build_source_graph(ev)) == []


@pytest.mark.parametrize(
    ("ids", "expected"),
    [
        ([], ""),
        (["", "target://st"], "target://st"),
        (["target://sh", "target://st"], "target://sh"),
        (["target://sh", "target://sh2"], ""),
    ],
)
def test_the_library_target_is_named_only_when_one_can_be(
    ids: list[str], expected: str
) -> None:
    build = BuildEvidence.from_dict(
        {
            "targets": [
                {"id": "target://sh", "kind": "shared_library"},
                {"id": "target://sh2", "kind": "shared_library"},
                {"id": "target://st", "kind": "static_library"},
            ]
        }
    )
    tus = [SourceAbiTu(tu_id=str(i), target_id=t) for i, t in enumerate(ids)]
    assert library_target(build, tus) == expected


def _argv_diff(old: str, new: str) -> list[tuple[str, str, str | None, str | None]]:
    sides = [
        BuildEvidence(compile_units=[CompileUnit(id="cu", argv=["c++", *a.split()])])
        for a in (old, new)
    ]
    return [
        (c.kind.value, c.symbol, c.old_value, c.new_value)
        for c in diff_build_evidence(*sides)
    ]


@pytest.mark.parametrize(
    ("old", "new", "option", "values"),
    [
        ("-O2", "-O3", "optimization", ("-O2", "-O3")),
        ("-O0 -O2", "-O2 -Os", "optimization", ("-O2", "-Os")),
        ("", "-fno-plt", "-fplt", (None, "off")),
        ("-ffast-math", "-fno-fast-math", "-ffast-math", ("on", "off")),
        ("-finline-limit=1", "-finline-limit=2", "-finline-limit", ("1", "2")),
    ],
)
def test_a_code_generation_option_is_build_context(
    old: str, new: str, option: str, values: tuple[str | None, str | None]
) -> None:
    assert _argv_diff(old, new) == [
        ("build_context_changed", f"build-option:{option}", *values)
    ]


@pytest.mark.parametrize(
    "flag",
    [
        "-O1",  # the other side says -O
        "-Wall",
        "-g3",
        "-DVERSION=2",
        "-Iother",
        "-fdiagnostics-color=always",
        "-ffile-prefix-map=/a=/b",
        "-fmodule-file=/x/m.pcm",
        "-frandom-seed=7",
        "-ObjC",
        "-MMD",
    ],
)
def test_an_option_with_no_effect_on_the_code_is_silent(flag: str) -> None:
    assert _argv_diff("-O", f"-O {flag}") == []


def test_an_abi_option_is_never_called_harmless() -> None:
    assert "build_context_changed" not in {
        kind for kind, *_ in _argv_diff("", "-fshort-enums -fPIC -mavx2 -flto")
    }


def test_a_side_with_no_commands_is_not_compared() -> None:
    unit = CompileUnit(id="cu", argv=["c++", "-O2"])
    assert (
        diff_build_evidence(BuildEvidence(), BuildEvidence(compile_units=[unit])) == []
    )


def test_another_generator_version_is_build_context_when_both_state_one() -> None:
    old, new, silent = (
        BuildEvidence(generators=[Generator(kind="cmake", version=v)])
        for v in ("3.28", "3.31", "")
    )
    assert [c.symbol for c in diff_build_evidence(old, new)] == ["generator:cmake"]
    assert diff_build_evidence(old, silent) == []


def test_only_a_new_missing_dependency_is_reported() -> None:
    edges = [f"ninja missingdeps: {n}.o uses gen.h (generated by gen)" for n in "abcde"]
    old = BuildEvidence(diagnostics=edges[:1])
    assert diff_build_evidence(old, BuildEvidence(diagnostics=edges[:1])) == []
    (change,) = diff_build_evidence(old, BuildEvidence(diagnostics=edges))
    assert change.new_value is not None
    assert "b.o uses gen.h" in change.new_value
    assert "a.o" not in change.new_value
    assert change.new_value.endswith("and 1 more")


@pytest.mark.parametrize("recovered", [True, False])
def test_targets_recovered_from_object_paths_prove_nothing_absent(
    tmp_path: Path, recovered: bool
) -> None:
    """Object directories name a target, not its headers or dependencies."""
    unit = _unit(tmp_path, tmp_path, "a.cpp", "CMakeFiles/area.dir/a.cpp.o")
    before = BuildEvidence(compile_units=[unit])
    if recovered:
        enrich_from_build_tree(tmp_path, before, [], allow_tools=False)
    else:
        before.targets = [Target(id="target://area", name="area")]
    after = _with_headers(tmp_path / "new", "b", generated=True)
    after.targets[0].dependencies.append("target://base")
    assert [t.id for t in before.targets] == ["target://area"]
    found = diff_source_graph_findings(*map(build_source_graph, (before, after)))
    assert bool(found) is not recovered


@pytest.mark.parametrize("known", [True, False])
@pytest.mark.parametrize(
    ("library", "tests", "expected"),
    [
        (("-O2", "-O3"), ("-O2", "-O2"), ["build-option:optimization"]),
        (("-O2", "-O2"), ("-O0", "-O1"), ["build-option:optimization@other-targets"]),
        (("-O2", "-O2"), ("-O2", "-O2"), []),
    ],
)
def test_a_code_generation_option_is_charged_to_the_target_that_uses_it(
    library: tuple[str, str], tests: tuple[str, str], expected: list[str], known: bool
) -> None:
    """Told apart only once the analyzed library's target is known."""
    sides = [
        BuildEvidence(
            compile_units=[
                CompileUnit(id="l", target_id="target://l", argv=["c++", lib]),
                CompileUnit(id="t", target_id="target://t", argv=["c++", test]),
            ],
            library_targets=["target://l"] if known else [],
        )
        for lib, test in zip(library, tests, strict=True)
    ]
    if not known:
        expected = [symbol.partition("@")[0] for symbol in expected]
    assert [c.symbol for c in diff_build_evidence(*sides)] == expected


@pytest.mark.parametrize("allow_tools", [True, False])
def test_ninja_is_asked_for_missing_dependencies_only_when_allowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, allow_tools: bool
) -> None:
    (tmp_path / "build.ninja").touch()
    (tmp_path / ".ninja_deps").touch()
    asked: list[list[str]] = []

    def run(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        asked.append(cmd[3:])
        if cmd[-1] != "missingdeps":
            return subprocess.CompletedProcess(cmd, 1, "", "no such tool")
        out = "Missing dep: b.o uses g.h (generated by gen)\nProcessed 2 nodes.\n"
        return subprocess.CompletedProcess(cmd, 3, out, "")

    monkeypatch.setattr(ninja_module.shutil, "which", lambda _: "ninja")
    monkeypatch.setattr(ninja_module, "run_bounded", run)
    ev = BuildEvidence()
    enrich_from_build_tree(tmp_path, ev, [], allow_tools=allow_tools)
    assert (["-t", "missingdeps"] in asked) is allow_tools
    found = ["ninja missingdeps: b.o uses g.h (generated by gen)"]
    assert ev.diagnostics == (found if allow_tools else [])


def test_an_old_ninja_without_the_tool_is_not_an_instability(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "build.ninja").touch()
    (tmp_path / ".ninja_deps").touch()
    monkeypatch.setattr(ninja_module.shutil, "which", lambda _: "ninja")
    monkeypatch.setattr(
        ninja_module,
        "run_bounded",
        lambda cmd, **_: subprocess.CompletedProcess(cmd, 1, "", "unknown tool"),
    )
    ev = BuildEvidence()
    enrich_from_build_tree(tmp_path, ev, [], allow_tools=True)
    assert diff_build_evidence(BuildEvidence(), ev) == []
