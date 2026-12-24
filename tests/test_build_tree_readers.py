# SPDX-License-Identifier: Apache-2.0
"""Build directories of each kind, written by hand, state one project alike.

``test_real_build_systems.py`` runs the real tools; this file keeps the readers
checked on a machine that has none of them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from abicheck.buildsource.adapters import CompileDbAdapter
from abicheck.buildsource.adapters.ninja import NinjaAdapter
from abicheck.buildsource.build_dir_discovery import (
    autodiscover_compile_db,
    compile_db_at,
    find_build_tree,
    passed_over,
)
from abicheck.buildsource.build_evidence import BuildEvidence
from abicheck.buildsource.build_tree_facts import (
    collect_build_tree,
    enrich_from_build_tree,
    find_build_root,
)
from abicheck.buildsource.target_scope import attribute_library

#: The one project: a library with an export map, and a test program with a flag
#: of its own.
LIB = "libfoo.so.1"
MAP = "{ global: foo_*; local: *; };\n"


def _write(path: Path, content: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content if isinstance(content, str) else json.dumps(content))


def _compile_db(root: Path, objects: str = "{}.p") -> None:
    _write(
        root / "compile_commands.json",
        [
            {
                "directory": str(root),
                "command": f"g++ {flags} -o {obj} -c {root.parent}/{src}",
                "file": f"{root.parent}/{src}",
                "output": obj,
            }
            for src, obj, flags in [
                ("foo.cpp", f"{objects.format('foo')}/foo.cpp.o", "-fPIC"),
                ("t.cpp", f"{objects.format('t')}/t.cpp.o", "-fno-exceptions"),
            ]
        ],
    )


def _cmake_db(root: Path) -> None:
    _compile_db(root, "CMakeFiles/{}.dir")


def _cmake_reply(root: Path) -> None:
    reply = root / ".cmake/api/v1/reply"
    src = root.parent

    def target(name: str, kind: str, source: str, flags: str, output: str, link: str):
        return {
            "name": name,
            "type": kind,
            "nameOnDisk": output,
            # An import library comes first on some platforms.
            "artifacts": [{"path": f"{output}.lib"}, {"path": output}],
            "dependencies": [] if name == "foo" else [{"id": "foo::@6890"}],
            "sources": [{"path": source}, {"path": "foo.hpp"}],
            "link": {"commandFragments": [{"fragment": link, "role": "flags"}]},
            "compileGroups": [
                {
                    "language": "CXX",
                    "sourceIndexes": [0, 99],
                    "compileCommandFragments": [{"fragment": flags}],
                    "defines": [{"define": "BUILDING=1"}],
                    "includes": [
                        {"path": str(src)},
                        {"path": "/opt/dep", "isSystem": True},
                    ],
                }
            ],
        }

    lib_link = f"-Wl,--version-script={src}/foo.map -Wl,-soname,{LIB}"
    _write(
        reply / "foo.json",
        target("foo", "SHARED_LIBRARY", "foo.cpp", "-fPIC", LIB, lib_link),
    )
    _write(
        reply / "t.json", target("t", "EXECUTABLE", "t.cpp", "-fno-exceptions", "t", "")
    )
    refs = [{"jsonFile": "foo.json"}, {"jsonFile": "t.json"}]
    _write(
        reply / "codemodel.json",
        {
            "paths": {"source": str(src), "build": str(root)},
            # Multi-config generators repeat every target.
            "configurations": [{"targets": refs}, {"targets": refs}],
        },
    )
    _write(
        reply / "toolchains.json",
        {
            "toolchains": [
                {
                    "language": "CXX",
                    "compiler": {"id": "GNU", "version": "13.3.0", "path": "g++"},
                }
            ]
        },
    )
    _write(
        reply / "index-1.json",
        {
            "cmake": {
                "version": {"string": "3.28"},
                "generator": {"name": "Unix Makefiles"},
            },
            "objects": [
                {"kind": "codemodel", "jsonFile": "codemodel.json"},
                {"kind": "toolchains", "jsonFile": "toolchains.json"},
            ],
        },
    )


def _meson_info(root: Path) -> None:
    src = root.parent

    def target(name: str, kind: str, source: str, output: str, params: list[str]):
        return {
            "name": name,
            "id": f"{name}@id",
            "type": kind,
            "filename": [str(root / output)],
            "depends": [] if name == "foo" else ["foo@id", "gone@id"],
            "target_sources": [
                {"language": "cpp", "sources": [str(src / source)]},
                {"linker": ["g++"], "parameters": params},
            ],
        }

    lib_params = [
        "-shared",
        f"-Wl,--version-script={src}/foo.map",
        f"-Wl,-soname,{LIB}",
    ]
    _write(
        root / "meson-info/intro-targets.json",
        [
            target("foo", "shared library", "foo.cpp", LIB, lib_params),
            target("t", "executable", "t.cpp", "t", []),
            {"name": "docs", "id": "docs@cus", "type": "custom", "filename": []},
        ],
    )
    _write(root / "meson-info/meson-info.json", {"meson_version": {"full": "1.3.2"}})
    _write(
        root / "meson-info/intro-compilers.json",
        {
            "host": {
                "cpp": {"id": "gcc", "version": "13.3.0", "exelist": ["ccache", "g++"]},
                "rust": {"id": "rustc", "version": "1"},
            }
        },
    )


def _read(root: Path, *, allow_tools: bool = False) -> BuildEvidence:
    """What a run reads from *root*, through the entry points a run uses."""
    db = compile_db_at(root)
    if db is None:
        ev = BuildEvidence()
        collect_build_tree(root, ev, [], allow_tools=allow_tools)
        return ev
    ev = CompileDbAdapter(db).collect()
    found = find_build_root(db, ev.compile_units)
    enrich_from_build_tree(found, ev, [], allow_tools=allow_tools)
    return ev


LAYOUTS = {
    "cmake-reply-and-db": (_cmake_reply, _cmake_db),
    "cmake-reply-only": (_cmake_reply,),
    "meson": (_meson_info, _compile_db),
}


@pytest.fixture(params=LAYOUTS)
def build_dir(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    root = tmp_path / "build"
    _write(tmp_path / "foo.map", MAP)
    for write in LAYOUTS[request.param]:
        write(root)
    return root


def test_every_layout_states_the_same_project(build_dir):
    ev = _read(build_dir)

    assert {Path(u.source).name: u.target_id for u in ev.compile_units} == {
        "foo.cpp": "target://foo",
        "t.cpp": "target://t",
    }
    assert {t.name: t.kind.value for t in ev.targets} == {
        "foo": "shared_library",
        "t": "executable",
    }
    assert {t.name: t.dependencies for t in ev.targets} == {
        "foo": [],
        "t": ["target://foo"],
    }
    links = {u.output: u for u in ev.link_units}
    assert set(links) == {LIB, "t"}
    assert links[LIB].soname == LIB
    assert links[LIB].version_script.endswith("foo.map")
    assert links[LIB].export_map_digest and not links["t"].export_map_digest
    assert [(t.compiler_id, t.version) for t in ev.toolchains] == [("GNU", "13.3.0")]


def test_every_layout_places_the_test_programs_flag(build_dir):
    ev = _read(build_dir)
    attribute_library(ev, [LIB])

    flagged = [o for o in ev.build_options if "exceptions" in f"{o.key}{o.value}"]
    assert flagged and not any(o.affects_library for o in flagged)


def test_editing_the_map_changes_only_the_librarys_digest(build_dir):
    before = {u.output: u.export_map_digest for u in _read(build_dir).link_units}
    export_map = build_dir.parent / "foo.map"

    # The linker reads neither line endings nor trailing blanks.
    export_map.write_bytes(MAP.replace("\n", "  \r\n").encode())
    assert {
        u.output: u.export_map_digest for u in _read(build_dir).link_units
    } == before

    export_map.write_text(MAP.replace("foo_*", "foo_*; bar_*"))
    after = {u.output: u.export_map_digest for u in _read(build_dir).link_units}
    assert {o for o in before if before[o] != after[o]} == {LIB}


@pytest.mark.parametrize("junk", ["", "{", "[]", "{}", "null", "[1]", '{"a": [1]}'])
def test_damaged_file_never_costs_the_compile_units(build_dir, junk):
    """Each metadata file in turn is truncated or holds another shape."""
    expected = {u.source for u in _read(build_dir).compile_units}
    has_db = (build_dir / "compile_commands.json").is_file()
    metadata = [
        p for p in build_dir.rglob("*.json") if p.name != "compile_commands.json"
    ]
    assert metadata
    for path in metadata:
        original = path.read_text()
        path.write_text(junk)
        ev = _read(build_dir)
        path.write_text(original)
        if has_db:
            assert {u.source for u in ev.compile_units} == expected, path.name


def test_same_meson_name_twice_keeps_the_targets_apart(tmp_path):
    root = tmp_path / "build"
    _meson_info(root)
    path = root / "meson-info/intro-targets.json"
    targets = json.loads(path.read_text())
    targets[1]["name"] = "foo"
    path.write_text(json.dumps(targets))
    _compile_db(root)

    ev = _read(root)

    assert len({t.id for t in ev.targets}) == 2
    assert len({u.target_id for u in ev.compile_units}) == 2


# -- ninja and make recipes ---------------------------------------------------


@pytest.mark.parametrize(
    ("command", "output", "kind"),
    [
        (": && g++ -shared -o libfoo.so foo.o && :", "libfoo.so", "shared_library"),
        ("ccache g++ -o t t.o libfoo.so", "t", "executable"),
        ("ar rcs libfoo.a foo.o", "libfoo.a", "static_library"),
        ("rm -f libfoo.a; ar rcs libfoo.a foo.o", "libfoo.a", "static_library"),
        ("link.exe /DLL /OUT:foo.dll foo.obj", "foo.dll", "shared_library"),
    ],
)
def test_ninja_link_step(command, output, kind):
    entry = {"directory": "/b", "command": command, "file": "foo.o", "output": output}
    (link,) = NinjaAdapter(compdb=json.dumps([entry]), graph="").collect().link_units

    assert (link.output, link.kind) == (output, kind)
    assert any(i.startswith(("foo.", "t.")) for i in link.inputs)


@pytest.mark.parametrize(
    "command", ["", ":", "cp foo.o bar.o", "g++ 'unbalanced", "touch x && echo done"]
)
def test_ninja_step_that_links_nothing(command):
    entry = {"directory": "/b", "command": command, "file": "foo.o", "output": "x"}
    ev = NinjaAdapter(compdb=json.dumps([entry, "junk", {}]), graph="").collect()

    assert (ev.link_units, ev.compile_units) == ([], [])


# -- choosing a build directory -----------------------------------------------


def test_choice_among_build_dirs_is_stable_and_named(tmp_path):
    names = ["build-release", "build-debug", "cmake-z", "a1", "a2", "a3", "a4"]
    for name in names:
        _compile_db(tmp_path / name)

    used = autodiscover_compile_db(tmp_path)

    assert used == tmp_path / "a1" / "compile_commands.json"
    note = passed_over(used, tmp_path)
    assert "a2" in note and "and 1 more" in note
    # The conventional name wins over the alphabet.
    _compile_db(tmp_path / "build")
    assert autodiscover_compile_db(tmp_path).parent.name == "build"


def test_copy_of_the_database_is_not_another_build(tmp_path):
    _compile_db(tmp_path / "build")
    used = tmp_path / "build" / "compile_commands.json"
    (tmp_path / "compile_commands.json").write_bytes(used.read_bytes())

    assert passed_over(used, tmp_path) == ""


@pytest.mark.parametrize("has_ninja", [True, False])
def test_build_dir_without_a_database(tmp_path, monkeypatch, has_ninja):
    monkeypatch.setattr(
        "abicheck.buildsource.build_dir_discovery.shutil.which",
        lambda _name: "/usr/bin/ninja" if has_ninja else None,
    )
    assert find_build_tree(tmp_path) is None
    _write(tmp_path / "out/build.ninja", "")
    expected = tmp_path / "out" if has_ninja else None
    assert find_build_tree(tmp_path) == expected
    # A File API reply needs no tool, and "build" is looked at first.
    _cmake_reply(tmp_path / "build")
    assert find_build_tree(tmp_path) == tmp_path / "build"


@pytest.mark.parametrize("missing", [None, Path("/nonexistent")])
def test_no_directory_is_no_build(missing):
    assert autodiscover_compile_db(missing) is None
    assert find_build_tree(missing) is None
    assert passed_over(Path("x.json"), missing) == ""
