# SPDX-License-Identifier: Apache-2.0
"""A specialization that stops being usable is a break, wherever its template is.

A dependency's specialization that the headers only name is not measured, and
that is not a change. These libraries look the same to a checker that does not
ask whether the template is still defined. The second half has the same shape for
a template parameter list: a respelled parameter explains one template only.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from tests._abicheck_subprocess import abicheck_command, abicheck_env

pytestmark = pytest.mark.integration

DECLARED = "template <class T> struct Box;\n"
PRIMARY = "template <class T> struct Box { T a; T b; };\n"
EXPLICIT = "template <> struct Box<int> { int a; int b; };\n"
BY_POINTER = '#include "impl.h"\nvoid f(Box<int> *);\n'
BY_VALUE = BY_POINTER + "inline int g(Box<int> &b) { return b.a; }\n"
LIBRARY = '#include "lib.h"\nvoid f(Box<int> *) {}\n'


def _report(tmp_path: Path, backend: str, *sides: dict[str, str]) -> dict[str, object]:
    command = abicheck_command("compare")
    for name, files in zip(("old", "new"), sides, strict=True):
        directory = tmp_path / name
        directory.mkdir()
        for file, text in files.items():
            (directory / file).write_text(text)
        library = directory / "libx.so"
        subprocess.run(
            ["g++", "-shared", "-fPIC", "-o", library, directory / "lib.cpp"],
            check=True,
        )
        command += [str(library), "--header", f"{name}={directory / 'lib.h'}"]
    out = tmp_path / "report.json"
    subprocess.run(
        [*command, "-o", f"json={out}"],
        check=False,
        capture_output=True,
        env=abicheck_env({"ABICHECK_AST_FRONTEND": backend}),
    )
    report: dict[str, object] = json.loads(out.read_text())
    return report


def _kinds(report: dict[str, object], symbol: str) -> set[str]:
    changes = report["changes"]
    assert isinstance(changes, list)
    return {c["kind"] for c in changes if c["symbol"] == symbol}


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("definition", [EXPLICIT, PRIMARY, PRIMARY + EXPLICIT])
def test_a_lost_definition_is_a_break(
    tmp_path: Path, backend: str, definition: str
) -> None:
    """The template is in a header that no option names as public."""
    report = _report(
        tmp_path,
        backend,
        {"lib.h": BY_VALUE, "impl.h": DECLARED + definition, "lib.cpp": LIBRARY},
        {"lib.h": BY_POINTER, "impl.h": DECLARED, "lib.cpp": LIBRARY},
    )
    assert report["verdict"] in ("API_BREAK", "BREAKING")
    # Clang lists the class of an instantiation as its pattern, `Box`.
    found = _kinds(report, "Box<int>") | _kinds(report, "Box")
    assert found & {"type_became_opaque", "type_removed"}


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_definition_that_is_only_unused_is_not(tmp_path: Path, backend: str) -> None:
    lib = '#include "impl.h"\nstruct Hidden;\nvoid f(Box<{}> *);\n'
    code = '#include "lib.h"\nvoid f(Box<int> *) {}\n'
    header = lib.format("int")
    use = "inline int g(const Box<int> &b) { return b.a; }\n"
    files = {"impl.h": PRIMARY, "lib.cpp": code}
    sides = ({**files, "lib.h": header}, {**files, "lib.h": header + use})
    report = _report(tmp_path, backend, *sides)
    assert report["verdict"] in ("COMPATIBLE", "COMPATIBLE_WITH_RISK")


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_respelled_template_does_not_hide_its_namesake(
    tmp_path: Path, backend: str
) -> None:
    header = (
        "namespace a {{ template <class T, int N = 1> struct Box {{ T v[N]; }}; }}\n"
        "namespace b {{ template <class T{extra}> struct Box {{ T v; }}; }}\n"
        "void take(a::Box<{spelled}> &b);\n"
    )
    code = '#include "lib.h"\nvoid take(a::Box<float> &b) { b.v[0] = 1; }\n'
    report = _report(
        tmp_path,
        backend,
        {"lib.h": header.format(extra="", spelled="float"), "lib.cpp": code},
        {"lib.h": header.format(extra=", int N", spelled="float, 1"), "lib.cpp": code},
    )
    assert "mandatory_template_param_added" in _kinds(report, "b::Box")
    assert not _kinds(report, "a::Box")


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_a_removed_default_is_reported_on_a_respelled_template(
    tmp_path: Path, backend: str
) -> None:
    header = "template <class T, int N{}> struct Box {{ T v[N]; }};\nvoid take(Box<{}> &b);\n"
    code = '#include "lib.h"\nvoid take(Box<float, 1> &b) { b.v[0] = 1; }\n'
    report = _report(
        tmp_path,
        backend,
        {"lib.h": header.format(" = 1", "float"), "lib.cpp": code},
        {"lib.h": header.format("", "float, 1"), "lib.cpp": code},
    )
    assert "mandatory_template_param_added" in _kinds(report, "Box")


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_an_unused_specialization_with_an_enumeration_argument_is_not_removed(
    tmp_path: Path, backend: str
) -> None:
    impl = (
        "enum class Mode { read, write };\n"
        "template <class T, Mode M> struct Acc { T *data; };\n"
    )
    header = '#include "impl.h"\nvoid f(int);\n'
    use = "inline int g(Acc<int, Mode::write> a) { return *a.data; }\n"
    files = {"impl.h": impl, "lib.cpp": '#include "lib.h"\nvoid f(int) {}\n'}
    sides = {**files, "lib.h": header + use}, {**files, "lib.h": header}
    report = _report(tmp_path, backend, *sides)
    changes = report["changes"]
    assert isinstance(changes, list)
    assert "type_removed" not in {c["kind"] for c in changes}
