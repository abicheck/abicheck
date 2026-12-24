# SPDX-License-Identifier: Apache-2.0
"""C++-linkage names a module interface exports, judged by an importer.

The oracle is clang: a break is an importer that compiles against the old
module and not against the new one. The library keeps its symbols, so only the
interface tells the two apart.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command, abicheck_env

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="uses ELF modules"),
    pytest.mark.skipif(not shutil.which("clang++"), reason="needs clang++"),
]

_KEEP = "export module m;\nexport int anchor() { return 0; }\n"

#: declaration, the client expression that names it, the finding for it.
DECLARATIONS = {
    "function": ("int f(int x) { return x; }", "f(1)", "func_removed"),
    "record": ("struct P { int x; };", "P{1}.x", "module_export_removed"),
    "enum": ("enum class E { a };", "int(E::a)", "module_export_removed"),
    "alias": ("using I = int;", "I(1)", "module_export_removed"),
    "variable": ("inline int v = 1;", "v", "module_export_removed"),
    "function_template": (
        "template <class T> T id(T t) { return t; }",
        "id(1)",
        "module_export_removed",
    ),
    "class_template": (
        "template <class T> struct Box { T t; };",
        "Box<int>{1}.t",
        "module_export_removed",
    ),
    "concept": (
        "template <class T> concept K = sizeof(T) > 1;",
        "K<int>",
        "module_export_removed",
    ),
}


def _build(directory: Path, source: str) -> None:
    directory.mkdir()
    (directory / "m.cppm").write_text(source)
    clang = ["clang++", "-std=c++20", "-fPIC"]
    for extra in (["--precompile", "-o", "m.pcm"], ["-shared", "-o", "liba.so"]):
        subprocess.run([*clang, "m.cppm", *extra], cwd=directory, check=True)


def _imports(directory: Path, expression: str) -> bool:
    (directory / "c.cpp").write_text(
        f"import m;\nint main() {{ return int({expression}); }}\n"
    )
    command = ["clang++", "-std=c++20", "-fmodule-file=m=m.pcm", "-fsyntax-only"]
    done = subprocess.run([*command, "c.cpp"], cwd=directory, capture_output=True)
    return done.returncode == 0


def _compare(tmp_path: Path) -> tuple[str, dict[str, set[str]]]:
    config = tmp_path / "config.yml"
    config.write_text("compile:\n  std: c++20\n  frontend: clang\n")
    report = tmp_path / "report.json"
    command = abicheck_command(
        "compare",
        str(tmp_path / "old/liba.so"),
        str(tmp_path / "new/liba.so"),
        f"-Hold={tmp_path / 'old/m.cppm'}",
        f"-Hnew={tmp_path / 'new/m.cppm'}",
        "--config",
        str(config),
        "-o",
        f"json={report}",
    )
    done = subprocess.run(command, env=abicheck_env(), capture_output=True, text=True)
    assert report.is_file(), done.stderr
    data = json.loads(report.read_text())
    found: dict[str, set[str]] = {}
    for change in data["changes"]:
        found.setdefault(change["kind"], set()).add(change["symbol"])
    return data["verdict"], found


@pytest.mark.parametrize("namespace", [False, True])
@pytest.mark.parametrize("name", DECLARATIONS)
def test_a_dropped_export_breaks_the_importer(
    tmp_path: Path, name: str, namespace: bool
) -> None:
    declaration, expression, kind = DECLARATIONS[name]
    if namespace:
        expression = f"[] {{ using namespace n; return int({expression}); }}()"
    for side, keyword in (("old", "export "), ("new", "")):
        text = keyword + declaration
        if namespace:
            text = f"namespace n {{ export int o() {{ return 0; }} {text} }}"
        _build(tmp_path / side, _KEEP + text + "\n")
    assert _imports(tmp_path / "old", expression)
    assert not _imports(tmp_path / "new", expression)

    verdict, found = _compare(tmp_path)

    assert verdict == "API_BREAK"
    # A function has its own finding; every other name shares this one.
    assert ("module_export_removed" in found) is (name != "function")
    assert len(found[kind]) == 1


@pytest.mark.parametrize("name", ["record", "enum"])
def test_a_layout_only_the_module_can_name_does_not_gate(
    tmp_path: Path, name: str
) -> None:
    old, new = {
        "record": ("struct H { int x; };", "struct H { long a; int x; };"),
        "enum": ("enum class H { a };", "enum class H { b, a };"),
    }[name]
    for side, text in (("old", old), ("new", new)):
        _build(tmp_path / side, _KEEP + text + "\n")
    assert _compare(tmp_path)[0] in ("NO_CHANGE", "COMPATIBLE")


@pytest.mark.parametrize(
    "exported",
    [
        "export struct P { H h; };",
        "export int f(H *h) { return h->x; }",
        "export H make() { return {}; }",
    ],
)
def test_an_unexported_type_an_export_reaches_still_counts(
    tmp_path: Path, exported: str
) -> None:
    for side, text in (("old", "int x;"), ("new", "long a; int x;")):
        _build(tmp_path / side, f"{_KEEP}struct H {{ {text} }};\n{exported}\n")
    verdict, found = _compare(tmp_path)
    assert verdict == "BREAKING"
    assert "H" in found["type_size_changed"]
    # It comes with the interface: nothing leaks out of a private header.
    assert "private_header_leak" not in found
