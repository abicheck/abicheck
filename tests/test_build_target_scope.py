# SPDX-License-Identifier: Apache-2.0
"""Which target a build fact belongs to, and what the comparison makes of it."""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest

from abicheck.buildsource.adapters import CMakeFileApiAdapter, CompileDbAdapter
from abicheck.buildsource.adapters.adapter_shared import derive_build_options
from abicheck.buildsource.build_diff import diff_build_evidence
from abicheck.buildsource.build_evidence import (
    BuildEvidence,
    CompileUnit,
    LinkUnit,
    Target,
    TargetKind,
)
from abicheck.buildsource.build_tree_facts import (
    enrich_from_build_tree,
    find_build_root,
)
from abicheck.buildsource.target_scope import attribute_library, scope_to_targets
from abicheck.model.change_catalog.kinds import ChangeKind

RISK_KINDS = {
    ChangeKind.EXCEPTIONS_MODE_CHANGED,
    ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED,
    ChangeKind.LINK_EXPORT_POLICY_CHANGED,
}


def _unit(source: str, target: str = "", flags: tuple[str, ...] = ()) -> CompileUnit:
    return CompileUnit(
        id=f"cu://{source}",
        source=source,
        output=source.replace(".cpp", ".o"),
        target_id=target,
        language="CXX",
        argv=["g++", *flags, "-c", source],
        abi_relevant_flags=list(flags),
    )


def _link(output: str, inputs: list[str], kind: str = "shared_library", **kw: str):
    return LinkUnit(
        id=f"link://{output}", output=output, kind=kind, inputs=inputs, **kw
    )


def _evidence(
    lib_flags: tuple[str, ...] = (),
    test_flags: tuple[str, ...] = (),
    *,
    attributed: bool = True,
    **link: str,
) -> BuildEvidence:
    ev = BuildEvidence(
        compile_units=[
            _unit("lib.cpp", flags=lib_flags),
            _unit("t.cpp", flags=test_flags),
        ],
        link_units=[
            _link("libfoo.so.1", ["lib.o"], **link),
            _link("t", ["t.o"], "executable"),
        ],
    )
    ev.build_options = derive_build_options(ev.compile_units)
    if attributed:
        attribute_library(ev, ["libfoo.so.1"])
    return ev


def _kinds(old: BuildEvidence, new: BuildEvidence) -> set[ChangeKind]:
    return {c.kind for c in diff_build_evidence(old, new)}


# -- the comparison -----------------------------------------------------------


@pytest.mark.parametrize("flag", ["-fno-exceptions", "-fabi-version=11", "-mavx2"])
def test_only_the_librarys_own_flags_are_a_risk(flag):
    plain = _evidence()

    own = _kinds(plain, _evidence(lib_flags=(flag,)))
    foreign = _kinds(plain, _evidence(test_flags=(flag,)))

    assert own & RISK_KINDS
    assert foreign == {ChangeKind.BUILD_CONTEXT_CHANGED}


def test_flag_moving_from_a_test_into_the_library_is_a_risk():
    old = _evidence(test_flags=("-fno-exceptions",))
    new = _evidence(lib_flags=("-fno-exceptions",), test_flags=("-fno-exceptions",))

    assert ChangeKind.EXCEPTIONS_MODE_CHANGED in _kinds(old, new)


def test_attribution_on_one_side_only_changes_nothing():
    """An older baseline knows no targets; its options must not read as removed."""
    old = _evidence(test_flags=("-fno-exceptions",), attributed=False)
    new = _evidence(test_flags=("-fno-exceptions",))

    assert _kinds(old, new) == set()
    assert _kinds(new, old) == set()


def test_attribution_survives_a_round_trip():
    ev = _evidence(test_flags=("-fno-exceptions",))
    again = BuildEvidence.from_dict(json.loads(json.dumps(ev.to_dict())))

    assert again.library_targets == ev.library_targets
    assert _kinds(ev, again) == set()


def test_flag_an_older_release_did_not_capture_is_read_from_its_command():
    """Learning a flag must not report it as added against an older baseline."""
    flag = "-fms-extensions"
    old = _evidence(lib_flags=(flag,))
    for unit in old.compile_units:
        unit.abi_relevant_flags = []
    old.build_options = []

    assert _kinds(old, _evidence(lib_flags=(flag,))) == set()


# -- export policy ------------------------------------------------------------


def _policy(path: str = "a.map", digest: str = "", soname: str = "x") -> BuildEvidence:
    return _evidence(version_script=path, export_map_digest=digest, soname=soname)


@pytest.mark.parametrize(
    ("old", "new", "changed"),
    [
        (_policy(digest="sha256:1"), _policy(digest="sha256:2"), True),
        (_policy(digest="sha256:1"), _policy(digest="sha256:1"), False),
        # Same contents under another name export the same symbols.
        (_policy("a.map", "sha256:1"), _policy("b.map", "sha256:1"), False),
        # An older baseline has no digest: only the path can be compared.
        (_policy(), _policy(digest="sha256:2"), False),
        (_policy("a.map"), _policy("b.map"), True),
        # Two checkouts of one project.
        (_policy("/old/src/a.map"), _policy("/new/src/a.map"), False),
        (_policy("/old/src/a.map"), _policy("/new/src/b.map"), True),
        (_policy(soname="libfoo.so.1"), _policy(soname="libfoo.so.2"), True),
        (_policy(digest="sha256:1"), _evidence(soname="x"), True),
    ],
)
def test_export_policy_change(old, new, changed):
    assert (ChangeKind.LINK_EXPORT_POLICY_CHANGED in _kinds(old, new)) is changed


def test_side_without_link_steps_says_nothing_about_policy():
    bare = _evidence()
    bare.link_units = []

    assert ChangeKind.LINK_EXPORT_POLICY_CHANGED not in _kinds(bare, _policy())


# -- membership ---------------------------------------------------------------


@pytest.mark.parametrize(
    "edges", list(itertools.product([False, True], repeat=3)), ids=str
)
def test_membership_follows_archives_but_not_shared_libraries(edges):
    """lib.so links a.a, a.a holds b.a; other.so links a.a or b.a as well."""
    lib_a, a_b, other_b = edges
    ev = BuildEvidence(
        compile_units=[_unit("lib.cpp"), _unit("a.cpp"), _unit("b.cpp")],
        link_units=[
            _link("lib.so", ["lib.o", *(["a.a"] if lib_a else []), "other.so"]),
            _link("a.a", ["a.o", *(["b.a"] if a_b else [])], "static_library"),
            _link("b.a", ["b.o"], "static_library"),
            _link("other.so", ["other.o", *(["b.a"] if other_b else [])]),
        ],
    )
    scope_to_targets(ev, ["lib.so"])
    kept = {u.source for u in ev.compile_units}

    assert "lib.cpp" in kept
    # a.a is used by lib.so or by nobody; unknown units are never dropped.
    assert "a.cpp" in kept
    # b.o is another library's only when that library links it and ours does not.
    assert ("b.cpp" in kept) is not (other_b and not (lib_a and a_b))


def test_target_graph_membership_stops_at_shared_libraries():
    def target(name: str, kind: TargetKind, deps: list[str]) -> Target:
        return Target(
            id=f"target://{name}",
            name=name,
            kind=kind,
            outputs=[name],
            dependencies=[f"target://{d}" for d in deps],
        )

    names = ["foo", "core", "obj", "plugin", "tool"]
    ev = BuildEvidence(
        targets=[
            target("foo", TargetKind.SHARED_LIBRARY, ["core", "plugin"]),
            target("core", TargetKind.STATIC_LIBRARY, ["obj"]),
            target("obj", TargetKind.OBJECT_LIBRARY, []),
            target("plugin", TargetKind.SHARED_LIBRARY, []),
            target("tool", TargetKind.EXECUTABLE, ["core"]),
        ],
        compile_units=[_unit(f"{n}.cpp", f"target://{n}") for n in names],
    )
    scope_to_targets(ev, ["foo"])

    assert {u.source for u in ev.compile_units} == {"foo.cpp", "core.cpp", "obj.cpp"}


@pytest.mark.parametrize(
    ("built", "analyzed", "matches"),
    [
        ("libfoo.so.1.2", "libfoo.so.1.2", True),
        ("build/libfoo.so.1.2", "libfoo.so", True),
        ("libfoo.la", "libfoo.so.3", True),
        ("libfoo.1.dylib", "libfoo.dylib", True),
        ("Foo.dll", "Foo.dll", True),
        ("libfoo.so", "libfoobar.so", False),
        ("libfoo_test.so", "libfoo.so", False),
    ],
)
def test_library_is_found_by_file_name(built, analyzed, matches):
    ev = BuildEvidence(
        compile_units=[_unit("lib.cpp")], link_units=[_link(built, ["lib.o"])]
    )
    attribute_library(ev, [analyzed])

    assert bool(ev.library_targets) is matches


def test_ambiguous_library_is_not_attributed():
    ev = BuildEvidence(
        compile_units=[_unit("a.cpp"), _unit("b.cpp")],
        link_units=[_link("x/libfoo.so", ["a.o"]), _link("y/libfoo.so", ["b.o"])],
    )
    attribute_library(ev, ["libfoo.so"])

    assert ev.library_targets == []


def test_unit_the_build_does_not_place_counts_as_the_librarys():
    ev = _evidence()
    ev.compile_units.append(_unit("stray.cpp", flags=("-fno-exceptions",)))
    ev.build_options = derive_build_options(ev.compile_units)
    attribute_library(ev, ["libfoo.so.1"])

    assert all(o.affects_library for o in ev.build_options if o.abi_relevant)


# -- build directories --------------------------------------------------------


@pytest.mark.parametrize(
    "directories",
    [
        ["/usr/include/c++/13", "/usr/include"],  # CMake 3.20+
        [{"path": "/usr/include/c++/13"}, {"path": "/usr/include"}],
        [],
    ],
)
def test_file_api_implicit_directories(tmp_path, directories):
    reply = tmp_path / ".cmake/api/v1/reply"
    reply.mkdir(parents=True)
    compiler = {
        "id": "GNU",
        "version": "13.3.0",
        "path": "/usr/bin/c++",
        "implicit": {"includeDirectories": directories, "linkDirectories": directories},
    }
    (reply / "toolchains-v1-x.json").write_text(
        json.dumps({"toolchains": [{"language": "CXX", "compiler": compiler}]})
    )
    (reply / "index-1.json").write_text(
        json.dumps(
            {"objects": [{"kind": "toolchains", "jsonFile": "toolchains-v1-x.json"}]}
        )
    )
    (toolchain,) = CMakeFileApiAdapter(tmp_path).collect().toolchains

    assert (toolchain.compiler_id, toolchain.version) == ("GNU", "13.3.0")
    assert len(toolchain.implicit_include_dirs) == len(directories)


def test_link_txt_of_two_subdirectories_with_equal_object_names(tmp_path):
    """Each target's link.txt runs in its own directory, so names repeat."""
    (tmp_path / "CMakeCache.txt").write_text("")
    (tmp_path / "foo.map").write_text("{ local: *; };")
    entries = []
    for sub, output, extra in [
        ("lib", "libfoo.so.1", f"-Wl,--version-script={tmp_path}/foo.map"),
        ("tests", "libhelper.so.1", ""),
    ]:
        objects = tmp_path / sub / "CMakeFiles" / f"{sub}.dir"
        objects.mkdir(parents=True)
        (objects / "link.txt").write_text(
            f"/usr/bin/c++ -shared {extra} -Wl,-soname,{output} -o {output} "
            f"CMakeFiles/{sub}.dir/x.cpp.o\n"
        )
        entries.append(
            {
                "directory": str(tmp_path / sub),
                "command": f"c++ -o CMakeFiles/{sub}.dir/x.cpp.o -c /src/{sub}/x.cpp",
                "file": f"/src/{sub}/x.cpp",
            }
        )
    db = tmp_path / "compile_commands.json"
    db.write_text(json.dumps(entries))
    ev = CompileDbAdapter(db).collect()
    root = find_build_root(db, ev.compile_units)
    assert root == tmp_path
    enrich_from_build_tree(root, ev, [], allow_tools=False)

    assert {u.output: u.target_id for u in ev.link_units} == {
        "lib/libfoo.so.1": "target://lib",
        "tests/libhelper.so.1": "target://tests",
    }
    assert {Path(u.source).parent.name: u.target_id for u in ev.compile_units} == {
        "lib": "target://lib",
        "tests": "target://tests",
    }
    assert [bool(u.export_map_digest) for u in ev.link_units] == [True, False]
