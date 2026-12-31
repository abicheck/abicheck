# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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
"""A layout behind a macro nobody states is named, and only then."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.compare.guarded_layouts import guarded_layout_warnings
from abicheck.compile_context import CompileContext
from abicheck.extract.headers.guarded_layouts import (
    LAYOUT,
    SCAN,
    attach_guarded_layouts,
    guarded_layouts,
)
from abicheck.extract.headers.layout_prober import Prober
from abicheck.header_conditionals import scan_conditional_fields
from abicheck.model import AbiSnapshot, RecordType
from tests._abicheck_subprocess import abicheck_command


def _snapshot(*records: str, **changes) -> AbiSnapshot:
    snap = AbiSnapshot(
        library="lib.so",
        version="1",
        types=[RecordType(name=name, kind="struct") for name in records],
    )
    snap.from_headers = True
    for name, value in changes.items():
        setattr(snap, name, value)
    return snap


def _guarded(macro: str, record: str = "Packet", **changes) -> AbiSnapshot:
    registry = {record: {"wide": {"guard": macro, "ambiguous": True}}}
    return _snapshot(record, conditional_fields=registry, **changes)


ALIGNED = """\
#if defined(__AVX512F__)
#define ALIGNED alignas(64)
#elif defined(__AVX2__)
#define ALIGNED alignas(32)
#else
#define ALIGNED alignas(8)
#endif
"""


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (
            ALIGNED + "struct ALIGNED Packet { int x; };",
            {"Packet": ["__AVX2__", "__AVX512F__"]},
        ),
        (
            "#ifdef BIG\n#define N 64\n#else\n#define N 8\n#endif\n"
            "class alignas(N) Lane final : public Base { int x; };",
            {"Lane": ["BIG"]},
        ),
        (
            "#ifdef BIG\n#define N 64\n#else\n#define N 8\n#endif\n"
            "struct __attribute__((aligned(N))) Lane { int x; };",
            {"Lane": ["BIG"]},
        ),
        # A default that a build can override.
        (
            "#ifndef N\n#define N 8\n#endif\nstruct S { char x[N]; };",
            {"S": ["N"]},
        ),
        # Any condition around a member, one or more macros, either arm.
        (
            "struct S {\n#if defined(A) && B > 2\n int w;\n#else\n int v;\n#endif\n};",
            {"S": ["A", "B"]},
        ),
        (
            "class S {\n#ifdef A\n virtual void g();\n#endif\n void h();\n};",
            {"S": ["A"]},
        ),
        # One definition in each arm.
        (
            "#ifdef A\nstruct S { int x; };\n#else\nstruct S { long x; };\n#endif",
            {"S": ["A"]},
        ),
        # A macro made from others stands for them.
        (
            "#ifdef __AVX__\n#define HAVE_SIMD 1\n#endif\n"
            "struct S {\n#ifdef HAVE_SIMD\n int w;\n#endif\n};",
            {"S": ["__AVX__"]},
        ),
        # One definition is one value, and an include guard is no choice.
        ("#ifdef A\n#define N 64\n#endif\nstruct alignas(N) S { int x; };", {}),
        (
            "#if !defined(S_H)\n#define S_H 1\n#define N 4\n"
            "struct S { char x[N]; };\n#endif",
            {},
        ),
        (
            "#include <stddef.h>\n#ifndef S_H\n#define S_H\n#ifdef BIG\n#define N 64\n"
            "#else\n#define N 8\n#endif\nstruct S { char x[N]; };\n#endif",
            {"S": ["BIG"]},
        ),
        (
            "#ifndef S_H\n#include <a.h>\n#define S_H\nstruct S {\n"
            " [[A(1)]] int x[2];\n};\n#endif",
            {},
        ),
        # A member of an unnamed member, and a record that only a typedef names.
        (
            "struct S {\n union {\n int a;\n#ifdef A\n long b[4];\n#endif\n } u;\n};",
            {"S": ["A"]},
        ),
        ("struct S {\n struct {\n#ifdef A\n int b;\n#endif\n };\n};", {"S": ["A"]}),
        (
            "typedef struct {\n#ifdef A\n int b;\n#endif\n int z;\n} S, *PS;",
            {"S": ["A"]},
        ),
        # A named one counts when a member has its type at once.
        (
            "struct S {\n struct In {\n#ifdef A\n int b;\n#endif\n } in;\n};",
            {"S": ["A"], "In": ["A"]},
        ),
        ("struct S {\n struct In {\n#ifdef A\n int b;\n#endif\n };\n};", {"In": ["A"]}),
        # Parentheses do not make every member a function.
        ("struct S {\n#ifdef A\n void (*cb)(int);\n#endif\n};", {"S": ["A"]}),
        (
            "struct S {\n#ifdef A\n std::function<void(int)> cb;\n#endif\n};",
            {"S": ["A"]},
        ),
        ("struct S {\n#ifdef A\n int x = f(1);\n#endif\n};", {"S": ["A"]}),
        ("struct S {\n#ifdef A\n int x{1};\n#endif\n};", {"S": ["A"]}),
        ("struct S {\n#ifdef A\n virtual void g() {}\n#endif\n};", {"S": ["A"]}),
        # A specialization is a record of its own.
        (
            "template<> struct Tr< int > : Base {\n#ifdef A\n int w;\n#endif\n};",
            {"Tr<int>": ["A"]},
        ),
        # What a guard holds ends with it.
        (
            "class S {\n#ifdef A\n int g() const { return x; }\n#endif\n int x;\n};",
            {},
        ),
        ("class S {\n#ifdef A\n Q_OBJECT\n#endif\n int x;\n};", {}),
        (
            "class S {\n#ifdef A\npublic:\n#else\nprivate:\n#endif\n int x;\n};",
            {},
        ),
        # Not part of the layout.
        ("struct S {\n#ifdef A\n void g(int a[4]);\n#endif\n int x;\n};", {}),
        ("struct S {\n#ifdef A\n static int g;\n#endif\n int x;\n};", {}),
        ("struct S {\n#ifdef A\n int g() { int y; return 0; }\n#endif\n};", {}),
        ("#ifndef S_H\n#define S_H\nstruct S { int x; };\n#endif", {}),
        ("#ifdef A\nstruct S { int x; };\n#endif", {}),
        # An export macro aligns nothing.
        ("#ifdef B\n#define API __x\n#endif\nstruct API S { int x; };", {}),
        ("#define A alignas(8)\nstruct A S { int x; };", {}),
        (ALIGNED + "struct Plain { int x; };", {}),
        (ALIGNED + "// struct ALIGNED Packet { int x; };", {}),
    ],
)
def test_an_alignment_behind_a_macro_is_found(source, found):
    assert guarded_layouts([source]) == found


@pytest.fixture
def no_compiler(monkeypatch):
    monkeypatch.setattr(
        Prober, "measure", lambda self, variants, **_: [{} for _ in variants]
    )


def test_the_scan_fills_the_registry_for_parsed_records(tmp_path, no_compiler):
    (tmp_path / "config.h").write_text(ALIGNED)
    (tmp_path / "api.h").write_text(
        "namespace v1 {\nstruct ALIGNED Packet {\n  int x;\n"
        "#ifdef WIDE\n  int wide;\n#endif\n};\n}\n"
        "struct Unparsed {\n#ifdef WIDE\n  int wide;\n#endif\n};\n"
    )
    snap = _snapshot("v1::Packet")
    attach_guarded_layouts(snap, [tmp_path])
    entry = {"guard": "WIDE __AVX2__ __AVX512F__", "ambiguous": True}
    scan = snap.conditional_fields.pop(SCAN)[LAYOUT]["scan"]
    assert scan["complete"] and scan["depends"]["WIDE"] == ["v1::Packet"]
    assert snap.conditional_fields == {"v1::Packet": {LAYOUT: entry}}

    binary = _snapshot("v1::Packet", from_headers=False)
    attach_guarded_layouts(binary, [tmp_path])
    assert binary.conditional_fields == {}


def test_a_long_header_takes_no_time():
    """Unbalanced and repeated groups must not make the patterns backtrack."""
    source = "struct " + "A(x) " * 5000 + "\n#ifdef Q\n" + "struct ((" * 2000
    assert guarded_layouts([source]) == {}


@pytest.mark.parametrize(
    "macro", ["__AVX512F__", "_OPENMP", "NDEBUG", "__ARM_FEATURE_SVE"]
)
def test_each_side_names_its_unstated_macro(macro):
    plain = _snapshot("Packet")
    (line,) = guarded_layout_warnings(plain, _guarded(macro))
    assert line.startswith("new side") and macro in line and "Packet" in line
    assert len(guarded_layout_warnings(_guarded(macro), _guarded(macro))) == 2
    assert guarded_layout_warnings(None, plain) == []


@pytest.mark.parametrize(
    "changes",
    [
        {"parsed_with_build_context": True},
        {"build_context_defines": {"OTHER"}},
        {"ast_compile_args": ("-DWIDE_ID=1",)},
        {"ast_compile_args": ("-U", "WIDE_ID")},
        {"from_headers": False},
    ],
)
def test_a_stated_macro_is_not_in_doubt(changes):
    assert guarded_layout_warnings(None, _guarded("WIDE_ID", **changes)) == []


@pytest.mark.parametrize(
    ("macro", "option"),
    [
        ("__AVX512F__", "-mavx512f"),
        ("__AVX512F__", "-march=haswell"),
        ("__AVX512F__", "-mno-avx512f"),
        ("_OPENMP", "-fopenmp"),
        ("_OPENMP", "-fno-openmp"),
        ("__OPTIMIZE__", "-O2"),
    ],
)
def test_an_option_of_the_parse_states_its_macros(macro, option):
    given = {"ast_compile_args": (option,)}
    assert guarded_layout_warnings(None, _guarded(macro, **given)) == []
    assert len(guarded_layout_warnings(None, _guarded("WIDE_ID", **given))) == 1


def test_records_of_a_template_are_found_by_their_arguments(tmp_path, no_compiler):
    header = tmp_path / "api.h"
    header.write_text(
        "namespace n {\ntemplate<class T> struct Tr {\n#ifdef A\n T a;\n#endif\n};\n"
        "template<> struct Tr<int> {\n#ifdef B\n int b;\n#endif\n};\n}\n"
    )
    snap = _snapshot("n::Tr<int>", "n::Tr<m::X>")
    attach_guarded_layouts(snap, [header])
    del snap.conditional_fields[SCAN]
    guards = {k: v[LAYOUT]["guard"] for k, v in snap.conditional_fields.items()}
    assert guards == {"n::Tr<int>": "B", "n::Tr<m::X>": "A"}


@pytest.mark.parametrize("macro", ["_WIN32", "__cplusplus", "__sparc__", "__ARM_ARCH"])
def test_a_platform_macro_is_not_in_doubt(macro):
    assert guarded_layout_warnings(None, _guarded(macro)) == []


def test_the_line_stays_short():
    registry = {f"R{i}": {"f": {"guard": f"M{i}"}} for i in range(9)}
    snap = _snapshot(*registry, conditional_fields=registry)
    (line,) = guarded_layout_warnings(None, snap)
    assert "R4 and 4 more" in line and "M4 and 4 more" in line and "R5" not in line


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")
@pytest.mark.parametrize("told", [False, True])
def test_the_released_library_alone_says_what_it_does_not_know(tmp_path, told):
    from tests._elf_capability import (
        freestanding_dso_driver,
        freestanding_header_options,
    )

    libraries, databases = [], []
    header = tmp_path / "api.h"
    header.write_text(ALIGNED + "struct ALIGNED Packet { int x; };\nint f(Packet*);\n")
    source = tmp_path / "a.cpp"
    source.write_text('#include "api.h"\nint f(Packet* p) { return p->x; }\n')
    for name, flags in (("old", []), ("new", ["-mavx2"])):
        root: Path = tmp_path / name
        root.mkdir()
        library = root / "liba.so"
        command = [
            *freestanding_dso_driver(),
            *flags,
            "-fPIC",
            "-shared",
            "-s",
            str(source),
        ]
        command += ["-o", str(library)]
        subprocess.run(command, check=True)
        database = root / "compile_commands.json"
        entry = {"directory": str(root), "file": str(source), "arguments": command}
        database.write_text(json.dumps([entry]))
        libraries.append(str(library))
        databases += ["--build-info", f"{name}={database}"]
    given = databases if told else []
    command = abicheck_command(
        "compare", *libraries, "-H", header, *given, *freestanding_header_options()
    )
    run = subprocess.run(command, capture_output=True, text=True)
    text = run.stdout + run.stderr
    named = [side for side in ("old", "new") if f"{side} side: the layout of" in text]
    assert (run.returncode, named) == ((4, []) if told else (0, ["old", "new"])), text


@pytest.mark.parametrize(
    "head",
    [
        "struct Packet",
        "struct API Packet",
        "struct API Packet final",
        "class alignas(64) Packet : public Base",
        "struct __attribute__((aligned(sizeof(int)))) API Packet",
    ],
)
def test_a_macro_before_the_name_is_not_the_name(head):
    source = f"{head} {{\npublic:\n#ifdef WIDE\n  int wide;\n#endif\n}};\n"
    assert scan_conditional_fields(source).keys() == {"Packet"}


@pytest.mark.parametrize(
    "source",
    [
        "struct S { char d[N]; };",
        "#define LEN N\nstruct S { char d[LEN]; };",
        "#define LEN (N * 2)\n#define ALL LEN\nstruct S { char d[ALL]; };",
        "#define LOOP LEN\n#define LEN LOOP + N\nstruct S { char d[LEN]; };",
        "#define AL alignas(N)\nstruct AL S { char d; };",
    ],
)
def test_a_macro_that_stands_for_another_is_followed(source):
    sizes = "#ifdef WIDE\n#define N 16\n#else\n#define N 8\n#endif\n"
    assert guarded_layouts([sizes + source]) == {"S": ["WIDE"]}
    assert guarded_layouts(["#define N 8\n" + source]) == {}


@pytest.mark.parametrize(
    ("option", "decides"),
    [
        ("-mtune=generic", False), ("-mcmodel=large", False), ("-mno-red-zone", False),
        ("-mavx2", True), ("-mno-sse4.2", True), ("-mcpu=native", True),
        ("-mgeneral-regs-only", True), ("/arch:AVX2", True), ("-mrdrnd", True),
    ],
)  # fmt: skip
def test_only_an_instruction_set_option_states_a_processor_macro(option, decides):
    snap = _guarded("__AVX512F__", ast_compile_args=(option,))
    assert (guarded_layout_warnings(None, snap) == []) is decides


def test_a_header_is_found_through_the_options_of_the_parse(tmp_path, no_compiler):
    dep = tmp_path / "dep"
    dep.mkdir()
    (dep / "conf.h").write_text("struct Packet {\n#ifdef WIDE\n int w;\n#endif\n};\n")
    header = tmp_path / "api" / "api.h"
    header.parent.mkdir()
    header.write_text("#include <conf.h>\n")
    for tokens in (("-I", str(dep)), (f"-isystem{dep}",)):
        snap = _snapshot("Packet")
        context = CompileContext(gcc_option_tokens=tokens)
        attach_guarded_layouts(snap, [header], compile_ctx=context)
        assert snap.conditional_fields["Packet"][LAYOUT]["guard"] == "WIDE"
