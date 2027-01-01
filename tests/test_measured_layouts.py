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
"""A type is measured under each setting of the macros its header tests."""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys

import pytest

from abicheck.buildsource.per_file_options import _least
from abicheck.compare.guarded_layouts import (
    _is_fixed_size,
    guarded_layout_changes,
    guarded_layout_warnings,
)
from abicheck.compile_context import CompileContext
from abicheck.extract.headers.guarded_layouts import (
    LAYOUT,
    SCAN,
    attach_guarded_layouts,
    attach_unit_layouts,
)
from abicheck.extract.headers.layout_prober import Containers
from abicheck.model import AbiSnapshot, RecordType, TypeField
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.guarded_layout import (
    measured_layouts,
    other_way_round,
    setting_of,
    sources_compared,
    unit_layouts,
)
from tests._abicheck_subprocess import abicheck_command
from tests._elf_capability import (
    freestanding_dso_driver,
    freestanding_header_options,
    macos_openmp_compiler,
)

needs_castxml = pytest.mark.skipif(
    shutil.which("castxml") is None, reason="needs castxml"
)


def _record(name: str, size: int, *fields: tuple[str, str, int]) -> RecordType:
    return RecordType(
        name=name,
        kind="struct",
        size_bits=size,
        alignment_bits=32,
        fields=[TypeField(n, t, offset_bits=o) for n, t, o in fields],
    )


def _snapshot(*records: RecordType, **changes) -> AbiSnapshot:
    snap = AbiSnapshot(library="lib.so", version="1", types=list(records))
    snap.from_headers = True
    for name, value in changes.items():
        setattr(snap, name, value)
    return snap


def _side(guard: str, layouts: dict[str, tuple[int, int]], **changes) -> AbiSnapshot:
    """``P{int x;}`` of 32 bits, with (size, offset of x) under other macros."""
    measured = {
        macro: {"size": size, "align": 32, "fields": {"x": [at, 32]}}
        for macro, (size, at) in layouts.items()
    }
    entry = {"guard": guard, "ambiguous": True, "layouts": measured}
    scan = {
        "complete": True,
        "depends": {guard: ["P"]} if guard else {},
        "same": {m: ["P"] for m, layout in layouts.items() if layout == (32, 0)},
    }
    registry = {SCAN: {LAYOUT: {"guard": "", "ambiguous": True, "scan": scan}}}
    if guard:
        registry["P"] = {LAYOUT: entry}
    record = _record("P", 32, ("x", "int", 0))
    return _snapshot(record, conditional_fields=registry, **changes)


def test_a_change_under_a_macro_follows_the_layouts():
    # Every pair of (absent, not measured, measured) sides against the definition.
    answers = [None, "unknown", (32, 0), (64, 0), (64, 32)]
    for old, new in itertools.product(answers, repeat=2):
        sides = [
            _side("", {})
            if a is None
            else _side("WIDE", {} if a == "unknown" else {"WIDE": a})
            for a in (old, new)
        ]
        real = [(32, 0) if a is None else a for a in (old, new)]
        # With neither side measured there is nothing to compare.
        expected = "unknown" not in real and real[0] != real[1]
        found = guarded_layout_changes(*sides)
        assert bool(found) is expected, (old, new)
        for change in found:
            assert change.kind is ChangeKind.LAYOUT_BUILD_CONFIG_UNVERIFIED
            assert change.symbol == "P" and "WIDE" in change.description


@pytest.mark.parametrize(
    "stated",
    [{"parsed_with_build_context": True}, {"build_context_defines": {"WIDE"}}],
)
def test_a_side_with_build_data_is_not_in_doubt(stated):
    old, new = _side("WIDE", {"WIDE": (32, 0)}), _side("WIDE", {"WIDE": (64, 0)})
    assert guarded_layout_changes(old, new)
    for name, value in stated.items():
        setattr(new, name, value)
    assert guarded_layout_changes(old, new) == []


def test_a_change_the_parse_already_shows_is_not_repeated():
    old, new = _side("WIDE", {"WIDE": (32, 0)}), _side("WIDE", {"WIDE": (64, 0)})
    new.declarations.types[0].size_bits = 96
    assert guarded_layout_changes(old, new) == []


def test_an_old_stored_snapshot_does_not_say_that_no_macro_is_tested():
    old, new = _side("", {}), _side("WIDE", {"WIDE": (64, 0)})
    assert guarded_layout_changes(old, new)
    del old.conditional_fields[SCAN]
    assert guarded_layout_changes(old, new) == []


def test_a_header_that_was_not_found_can_test_the_macro():
    old, new = _side("", {}), _side("WIDE", {"WIDE": (64, 0)})
    old.conditional_fields[SCAN][LAYOUT]["scan"]["complete"] = False
    assert guarded_layout_changes(old, new) == []


def test_the_warning_gives_the_sizes():
    (line,) = guarded_layout_warnings(None, _side("WIDE", {"WIDE": (64, 0)}))
    assert "P (4 bytes, 8 with the other setting of WIDE)" in line


@pytest.mark.parametrize(
    ("macro", "defined", "options"),
    [
        ("__AVX512F__", False, "-mavx512f"),
        ("__SSE4_2__", False, "-msse4.2"),
        ("WIDE", False, "-DWIDE=1"),
        ("WIDE", True, "-UWIDE"),
    ],
)
def test_the_option_that_turns_a_macro_over(macro, defined, options):
    assert other_way_round(macro, defined=defined) == (options,)


@pytest.mark.parametrize("default", ["0", "1", "0x0", "0x10", "8", "010", "(1)", "2u"])
def test_the_two_settings_of_a_default_differ(default):
    here = setting_of("WIDE", defined=True, default=default)
    (there,) = other_way_round("WIDE", defined=True, default=default)
    assert here.startswith("-DWIDE=") and here != there
    assert here.endswith("=0") is (default in ("0", "0x0"))


def test_an_optional_probe_does_not_stop_the_dump(tmp_path, monkeypatch):
    def full(*_args, **_kwargs):
        raise OSError("no space left on device")

    monkeypatch.setattr("tempfile.TemporaryDirectory", full)
    header = tmp_path / "api.h"
    header.write_text(HEADER)
    snap = _parsed_sizes({"Vec": 256})
    attach_guarded_layouts(snap, [header])
    assert not measured_layouts(snap, "Vec")


def test_the_holders_of_a_record_follow_it():
    records = [
        _record("n::Vec", 32),
        _record("Holder", 32, ("v", "n::Vec", 0)),
        _record("Outer", 32, ("h", "Holder[2]", 0)),
        _record("Vector", 32, ("i", "int", 0)),
    ]
    containers = Containers({record.name: record for record in records})
    assert containers.around({"n::Vec"}) == {"n::Vec", "Holder", "Outer"}


HEADER = """\
#ifndef API_H
#define API_H
#ifdef __AVX512F__
#define LANES 16
#else
#define LANES 8
#endif
struct Vec { float d[LANES]; };
struct Plain { int i; };
#endif
"""


# A synthetic snapshot has no ELF target for the AVX layout probe to infer.
def _probe_context(**kwargs) -> CompileContext:
    if sys.platform == "darwin":
        tokens = kwargs.pop("gcc_option_tokens", ())
        return CompileContext(
            gcc_path="clang++",
            gcc_option_tokens=("--target=x86_64-linux-gnu", *tokens),
            **kwargs,
        )
    return CompileContext(**kwargs)


def _parsed_sizes(sizes: dict[str, int]) -> AbiSnapshot:
    snap = _snapshot(
        _record("Vec", sizes["Vec"], ("d", "float[8]", 0)),
        _record("Plain", 32, ("i", "int", 0)),
    )
    snap.ast_producer = "castxml"
    return snap


@pytest.mark.integration
@needs_castxml
def test_the_compiler_measures_the_other_setting(tmp_path):
    header = tmp_path / "api.h"
    header.write_text(HEADER)
    snap = _parsed_sizes({"Vec": 256})
    attach_guarded_layouts(snap, [header], compile_ctx=_probe_context())
    layouts = measured_layouts(snap, "Vec")
    assert {m: (v["size"], v["fields"]) for m, v in layouts.items()} == {
        "__AVX512F__": (512, {"d": [0, 512]})
    }
    assert not measured_layouts(snap, "Plain")


@pytest.mark.integration
@needs_castxml
@pytest.mark.parametrize("option", ["-mavx512f", "-mavx2"])
def test_the_layouts_of_the_sources_are_compared(tmp_path, option):
    header = tmp_path / "api.h"
    header.write_text(HEADER)
    snap = _parsed_sizes({"Vec": 256})
    context = _probe_context(unit_options=((), ((), (option,))))
    attach_unit_layouts(snap, [header], compile_ctx=context)
    snap.parsed_with_build_context = True
    layouts = unit_layouts(snap, "Vec")
    sizes = {options: layout["size"] for options, layout in layouts.items()}
    limits = str(snap.dump_provenance)
    if option == "-mavx2":  # The two sources agree on every type.
        assert not sizes and "__AVX512F__" not in limits
    else:
        assert sizes == {"none of these options": 256, "-mavx512f": 512}
        assert "headers test __AVX512F__" in limits


def _units(**layouts: tuple[int, int]) -> AbiSnapshot:
    """``P`` with (size, offset of x) under the options of some sources."""
    snap = _side("", {}, parsed_with_build_context=True)
    snap.conditional_fields[SCAN][LAYOUT]["sources"] = True
    if layouts:
        snap.conditional_fields["P"] = {
            LAYOUT: {
                "guard": "",
                "ambiguous": True,
                "units": {
                    options: {"size": size, "align": 32, "fields": {"x": [at, 32]}}
                    for options, (size, at) in layouts.items()
                },
            }
        }
    return snap


@pytest.mark.parametrize(
    ("old", "new", "said"),
    [
        ({}, {"a": (32, 0), "b": (64, 0)}, "4 bytes with a, 8 bytes with b"),
        ({}, {"a": (64, 0), "b": (64, 32)}, "x at byte 0 -> 4"),
        ({"a": (32, 0), "b": (64, 0)}, {"a": (32, 0), "b": (64, 0)}, ""),
        ({"a": (32, 0), "b": (64, 0)}, {"a": (32, 0), "b": (96, 0)}, "8 -> 12 bytes"),
        ({"a": (32, 0), "b": (64, 0)}, {"a": (32, 0), "c": (96, 0)}, ""),
        ({"a": (32, 0), "b": (64, 0)}, {}, ""),
        ({}, {}, ""),
    ],
)
def test_a_layout_that_starts_to_depend_on_the_source_is_a_risk(old, new, said):
    before, after = _units(**old), _units(**new)
    found = guarded_layout_changes(before, after)
    assert [c.kind for c in found] == (
        [ChangeKind.LAYOUT_BUILD_CONFIG_UNVERIFIED] if said else []
    )
    assert not said or said in found[0].description
    lines = guarded_layout_warnings(before, after)
    assert [line.split()[0] for line in lines] == ["old"] * bool(old) + ["new"] * bool(
        new
    )


def test_a_baseline_that_nobody_looked_at_does_not_say_its_sources_agreed():
    old, new = _units(), _units(a=(32, 0), b=(64, 0))
    assert guarded_layout_changes(old, new)
    del old.conditional_fields[SCAN][LAYOUT]["sources"]
    assert guarded_layout_changes(old, new) == []


def test_a_build_whose_sources_agree_says_so():
    old = _parsed_sizes({"Vec": 256})
    # A compile database none of whose sources has the header says nothing.
    old.parsed_with_build_context = True
    attach_unit_layouts(old, [], compile_ctx=CompileContext())
    assert not sources_compared(old)
    attach_unit_layouts(old, [], compile_ctx=CompileContext(), folded=True)
    assert sources_compared(old)


def test_without_unit_options_there_is_nothing_to_measure():
    snap = _parsed_sizes({"Vec": 256})
    attach_unit_layouts(snap, [], compile_ctx=CompileContext())
    assert snap.conditional_fields == {}


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")
@pytest.mark.parametrize(("told", "stored"), itertools.product([False, True], repeat=2))
def test_a_library_with_one_source_for_another_processor(tmp_path, told, stored):
    """The new release builds one of its two sources with ``-mavx512f``."""
    operands, options = [], []
    for side in ("old", "new"):
        root = tmp_path / side
        root.mkdir()
        (root / "api.h").write_text(HEADER + "float a(Vec*); float b(Vec*);\n")
        entries, objects = [], []
        for name in "ab":
            source = root / f"{name}.cpp"
            source.write_text(
                f'#include "api.h"\nfloat {name}(Vec* v) {{ return v->d[0]; }}\n'
            )
            isa = ["-mavx512f"] if (side, name) == ("new", "b") else []
            command = [
                *freestanding_dso_driver(),
                *isa,
                "-fPIC",
                "-c",
                str(source),
                "-o",
                f"{source}.o",
            ]
            subprocess.run(command, check=True)
            objects.append(f"{source}.o")
            entries.append(
                {"directory": str(root), "file": str(source), "arguments": command}
            )
        library = root / "liba.so"
        subprocess.run(
            [*freestanding_dso_driver(), "-shared", "-s", *objects, "-o", str(library)],
            check=True,
        )
        database = root / "compile_commands.json"
        database.write_text(json.dumps(entries))
        info = ["--build-info", str(database)] if told else []
        if stored:
            snapshot = tmp_path / f"{side}.json"
            command = abicheck_command(
                "dump",
                library,
                "-H",
                root / "api.h",
                *info,
                *freestanding_header_options(),
                "-o",
                snapshot,
            )
            subprocess.run(command, check=True, capture_output=True)
            operands.append(snapshot)
        else:
            operands.append(library)
            options += ["-H", f"{side}={root / 'api.h'}"]
            options += ["--build-info", f"{side}={database}"] if told else []
    report = tmp_path / "report.json"
    if not stored:
        options += freestanding_header_options()
    command = abicheck_command("compare", *operands, *options, "-o", f"json={report}")
    run = subprocess.run(command, capture_output=True, text=True)
    text = run.stdout + run.stderr
    written = report.read_text()
    assert run.returncode == 0, text
    assert ("depends on the source" in written) is told
    if told:
        assert "64 bytes with -mavx512f, 32 bytes with none of these options" in written
    else:
        assert "32 bytes, 64 with the other setting of __AVX512F__" in written


@pytest.mark.parametrize(
    ("spelled", "known"),
    [
        ("char[4]", True), ("const unsigned int", True), ("size_t[2]", True),
        ("void *[4]", True), ("Vec *const", True), ("std::uint8_t[8]", True),
        ("Vec", False), ("Vec[2]", False), ("std::array<char *, 2>", False),
        ("mode_t", False), ("__m512", True), ("const double[2][3]", True),
        ("void (*)(Vec)", True), ("std::vector<Vec *>", False),
    ],
)  # fmt: skip
def test_the_size_of_a_library_type_is_not_carried_over(spelled, known):
    assert (_is_fixed_size(spelled)) is known


S = "struct S { int a;\n#ifdef WIDE\n long b;%s\n#endif\n};"
OUTER = "struct Outer { S s; int t; };"
DEFAULT = "#ifndef WIDE\n#define WIDE 0\n#endif\n"
#: Old and new files of a header, and the records with a finding. Each has ``S``.
CASES: dict[str, tuple[dict[str, str], dict[str, str], set[str]]] = {
    "a member under the macro": (
        {"api.h": S % "" + OUTER}, {"api.h": S % " long c;" + OUTER}, {"S", "Outer"}
    ),
    "a new condition": ({"api.h": "struct S { int a; };"}, {"api.h": S % ""}, {"S"}),
    "the same record in an included header": (
        {"api.h": S % "" + OUTER},
        {"api.h": '#include "detail.h"\n' + OUTER, "detail.h": S % ""},
        set(),
    ),
    "a default for the macro": (
        {"api.h": (S % "").replace("ifdef", "if") + OUTER},
        {"api.h": DEFAULT + (S % "").replace("ifdef", "if") + OUTER},
        set(),
    ),
    "a member under a macro with a default": (
        {"api.h": DEFAULT + (S % "").replace("ifdef", "if")},
        {"api.h": DEFAULT + (S % " long c;").replace("ifdef", "if")},
        {"S"},
    ),
    "a default turned round": (
        {"api.h": DEFAULT + "struct S { char a[WIDE ? 8 : 4]; };"},
        {"api.h": DEFAULT.replace("0", "1") + "struct S { char a[WIDE ? 4 : 8]; };"},
        {"S"},
    ),
    "another default for the same layouts": (
        {"api.h": DEFAULT + "struct S { int a; char b[WIDE ? 4 : 4]; };"},
        {"api.h": DEFAULT.replace("0", "1") + "struct S { int a; char b[WIDE ? 4 : 4]; };"},
        set(),
    ),
    "a member whose own type changed": (
        {"api.h": "struct In { char a[4];\n#ifdef WIDE\nchar b[4];\n#endif\n};\n"
            "union S { In i; char all[16]; };"},
        {"api.h": "struct In { char a[8]; };\nunion S { In i; char all[16]; };"},
        set(),
    ),
    "a default turned round with the layouts": (
        {"api.h": DEFAULT + "struct In { char a[WIDE ? 8 : 4]; };\n"
            "union S { In i; char all[16]; };"},
        {"api.h": DEFAULT.replace("0", "1") + "struct In { char a[WIDE ? 8 : 4]; };\n"
            "union S { In i; char all[16]; };"},
        set(),
    ),
    "a member of a union that gets longer": (
        {"api.h": "union S { char a[4]; char all[16]; };"},
        {"api.h": "#ifdef WIDE\n#define N 8\n#else\n#define N 4\n#endif\n#define LEN N\n"
            "union S { char a[LEN]; char all[16]; };"},
        {"S"},
    ),
    "a header that nobody has": (
        {"api.h": S % "" + OUTER},
        {"api.h": "#ifdef WITH_FOO\n#include <foo.h>\n#endif\n" + S % "" + OUTER},
        set(),
    ),
    "a setting the header refuses": (
        {"api.h": "#ifdef WIDE\n#error no\n#endif\n" + S % ""},
        {"api.h": "#ifdef WIDE\n#error no\n#endif\n" + S % " long c;"},
        set(),
    ),
    "another system": (
        {"api.h": (S % "").replace("WIDE", "__sun")},
        {"api.h": (S % " long c;").replace("WIDE", "__sun")},
        set(),
    ),
    "two records of one name": (
        {"api.h": f"namespace a {{ {S % ''} }} namespace b {{ struct S {{ int a; }}; }}"},
        {"api.h": f"namespace a {{ {S % ' long c;'} }} namespace b {{ struct S {{ int a; }}; }}"},
        {"a::S"},
    ),
    "more macros than are measured": (
        {"api.h": S % "" + OUTER},
        {"api.h": S % "" + OUTER + "".join(
            f"struct T{i} {{ int a;\n#ifdef M{i}\n int b;\n#endif\n}};\n" for i in range(9)
        )},
        set(),
    ),
}  # fmt: skip


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")
@pytest.mark.parametrize("live", [False, True], ids=["stored", "live"])
@pytest.mark.parametrize("case", CASES)
def test_a_finding_needs_a_changed_layout(tmp_path, case, live):
    *sides, expected = CASES[case]
    operands, options = [], []
    for side, files in zip(("old", "new"), sides):
        root = tmp_path / side
        root.mkdir()
        for name, text in files.items():
            (root / name).write_text(f'#pragma once\n{text}\nextern "C" int f();\n')
        source = root / "lib.cpp"
        source.write_text('extern "C" int f() { return 1; }\n')
        library = root / "lib.so"
        command = [
            *freestanding_dso_driver(),
            "-shared",
            "-fPIC",
            "-s",
            str(source),
            "-o",
            str(library),
        ]
        subprocess.run(command, check=True)
        if live:
            operands.append(library)
            options += ["-H", f"{side}={root / 'api.h'}"]
        else:
            operands.append(tmp_path / f"{side}.json")
            command = abicheck_command(
                "dump", library, "-H", root / "api.h", "-o", operands[-1]
            )
            subprocess.run(command, check=True, capture_output=True)
    report = tmp_path / "report.json"
    command = abicheck_command("compare", *operands, *options, "-o", f"json={report}")
    subprocess.run(command, capture_output=True, text=True)
    found = [
        change["symbol"]
        for change in json.loads(report.read_text())["changes"]
        if change["kind"] == "layout_build_config_unverified"
    ]
    assert set(found) == expected


#: Header and the options of the two sources; whether ``P`` has two layouts, and
#: whether something else in the header depends on the source.
PER_SOURCE = {
    "a type for one source alone": (
        "#ifdef __AVX2__\nstruct Z { float v[8]; };\n#endif\n"
        "struct P { int a;\n#ifdef __AVX2__\n int b;\n#endif\n};",
        True,
    ),
    "a union with one more view": (
        "union P { float f[8];\n#ifdef __AVX2__\n int i[8];\n#endif\n};",
        False,
    ),
    "one more virtual function": (
        "struct P { virtual ~P();\n#ifdef __AVX2__\n virtual int f();\n#endif\n"
        " virtual int g(); };",
        False,
    ),
    "a typedef": (
        "struct P { int a; };\n#ifdef __AVX2__\ntypedef long idx;\n#else\n"
        "typedef int idx;\n#endif",
        False,
    ),
}


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")
@pytest.mark.parametrize("program", [False, True], ids=["library", "test program"])
@pytest.mark.parametrize("case", PER_SOURCE)
def test_what_two_sources_make_of_one_header(tmp_path, case, program):
    text, differs = PER_SOURCE[case]
    (tmp_path / "api.h").write_text(f'#pragma once\n{text}\nextern "C" int f(P*);\n')
    entries = []
    for name, body, option in (
        ("a", "int f(P*) { return 1; }", "-msse2"),
        (
            "b",
            "int main() {}" if program else "static int g(P*) { return 1; }",
            "-mavx2",
        ),
    ):
        (tmp_path / f"{name}.cpp").write_text(f'#include "api.h"\n{body}\n')
        command = [*freestanding_dso_driver(), option, "-fPIC", "-c", f"{name}.cpp"]
        entries.append(
            {"directory": str(tmp_path), "file": f"{name}.cpp", "arguments": command}
        )
    database = tmp_path / "compile_commands.json"
    database.write_text(json.dumps(entries))
    command = [*freestanding_dso_driver(), "-shared", "-fPIC", "a.cpp", "-o", "lib.so"]
    subprocess.run(command, check=True, cwd=tmp_path)
    dump = tmp_path / "dump.json"
    command = abicheck_command(
        *("dump", tmp_path / "lib.so", "-H", tmp_path / "api.h"),
        *("--build-info", database, "-o", dump),
        *freestanding_header_options(),
    )
    subprocess.run(command, check=True, capture_output=True)
    report = tmp_path / "report.json"
    command = abicheck_command("compare", dump, dump, "-o", f"json={report}")
    subprocess.run(command, check=True, capture_output=True)
    written = report.read_text()
    assert ("lay out P (" in written) is (differs and not program)
    assert ("headers test __AVX2__" in written) is not program


@pytest.mark.parametrize(
    ("before", "after"),
    [
        (["-msse4.2", "-mavx512f"], ["-msse4.2", "-mavx2", "-mavx512f"]),
        (["-msse4.2", "-mavx2"], ["-msse4.2", "-mavx2", "-march=skylake-avx512"]),
        (["-mavx2", "-mavx2 -mfma"], ["-mavx2 -mfma", "-mavx2", "-mavx512f"]),
        (["", "-mavx2"], ["-mavx512f", "-mavx2", ""]),
        (["-maes", "-mavx2"], ["-mavx512f", "-mavx2", "-maes"]),
    ],
)
def test_a_new_kernel_keeps_the_context_of_the_headers(before, after):
    first, second = (_least([c.split() for c in side]) for side in (before, after))
    assert first == second


@pytest.mark.integration
@needs_castxml
def test_a_macro_of_the_parse_does_not_reach_every_source(tmp_path):
    """The caller sets ``_OPENMP``; one of the sources is built without it."""
    header = tmp_path / "api.h"
    header.write_text(HEADER.replace("__AVX512F__", "_OPENMP"))
    on = "-D_OPENMP=201511"
    split = ("-Xclang", "-D", "-Xclang", "_OPENMP=201511")
    for tokens in ((on,), ("-D", split[-1]), (f"-Wp,{on}",), split[:1] + (on,), split):
        snap = _parsed_sizes({"Vec": 512})
        context = CompileContext(
            gcc_path=macos_openmp_compiler() if sys.platform == "darwin" else None,
            gcc_option_tokens=tokens,
            unit_options=((), ((), (on,))),
        )
        attach_unit_layouts(snap, [header], compile_ctx=context)
        layouts = unit_layouts(snap, "Vec").values()
        assert sorted(layout["size"] for layout in layouts) == [256, 512]


@pytest.mark.integration
@pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")
def test_the_probes_run_before_the_generated_headers_go(tmp_path, monkeypatch):
    from click.testing import CliRunner

    from abicheck.cli import main
    from abicheck.workflows.artifact import execute, resolved_plan

    order = []
    for name in ("attach_guarded_layouts", "attach_unit_layouts"):
        monkeypatch.setattr(execute, name, lambda *_, _n=name, **__: order.append(_n))
    monkeypatch.setattr(
        resolved_plan.ResolvedArtifactPlan,
        "run_cleanups",
        lambda _self: order.append("cleanups"),
    )
    (tmp_path / "api.h").write_text('extern "C" int f();\n')
    source, library = tmp_path / "a.cpp", tmp_path / "a.so"
    source.write_text('extern "C" int f() { return 1; }\n')
    command = [
        *freestanding_dso_driver(),
        "-shared",
        "-fPIC",
        str(source),
        "-o",
        str(library),
    ]
    subprocess.run(command, check=True)
    header = str(tmp_path / "api.h")
    result = CliRunner().invoke(
        main, ["compare", str(library), str(library), "-H", header]
    )
    assert result.exit_code == 0, result.output
    side = ["attach_guarded_layouts", "attach_unit_layouts", "cleanups"]
    assert order[:3] == side


@pytest.mark.parametrize("position", [":2:5:", "(2,5):"])
def test_windows_layout_diagnostics_respect_header_rejections(
    tmp_path, monkeypatch, position
):
    from abicheck.extract.headers import layout_prober

    def result(*args, **kwargs):
        nonlocal iteration
        iteration += 1
        size = 32 if iteration == 1 else 64
        message = (
            rf"C:\some path\{iteration}\probe.cpp{position} error: cannot initialize "
            f"a variable of type 'int' with an rvalue of type 'char (*)[{size}][4]'\n"
        )
        if iteration == 3:
            message += rf"C:\api\myprobe.cpp{position} error: invalid setting"
        return subprocess.CompletedProcess([], 1, stderr=message)

    iteration = 0
    probe = layout_prober.Prober(
        _parsed_sizes({"Vec": 256}), [tmp_path / "api.h"], [], None, {"Vec"}
    )
    monkeypatch.setattr(
        probe, "_command", lambda path, options, without: ["clang", *options, str(path)]
    )
    monkeypatch.setattr(layout_prober, "run_bounded", result)
    assert probe.measure([()]) == [{"Vec": {"size": 256, "align": 32, "fields": {}}}]
    assert probe.measure([("-mavx512f",)]) == [
        {"Vec": {"size": 512, "align": 32, "fields": {}}}
    ]
    assert probe.measure([("-mavx2",)]) == [{}]
