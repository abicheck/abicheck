# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Cause attribution on libraries a real compiler built (ADR-098 D5).

The oracle is the build: the same source compiled with and without
``-fvisibility=hidden``, so which entities lost their export is known from
the source (every one without an explicit ``visibility("default")``), not
from the matcher under test.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(not sys.platform.startswith("linux"), reason="ELF only"),
    pytest.mark.skipif(shutil.which("gcc") is None, reason="needs gcc"),
]

_RULE = "symbols.default-visibility-hidden.unexported"
_HEADER = "int f1(int);\nint f2(int);\nextern int gv;\nint api(int);\n"
_SOURCE = """#include "a.h"
int gv = 1;
int f1(int x) { return x; }
int f2(int x) { return x + 1; }
__attribute__((visibility("default"))) int api(int x) { return x * 2; }
"""
#: What the source says -fvisibility=hidden hides: everything but `api`.
_HIDDEN = {"f1", "f2", "gv"}


def _build(tmp: Path, name: str, flags: list[str], source: str = _SOURCE) -> Path:
    (tmp / "a.h").write_text(_HEADER, encoding="utf-8")
    src = tmp / f"{name}.c"
    src.write_text(source, encoding="utf-8")
    out = tmp / f"{name}.so"
    subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", *flags, str(src), "-o", str(out)],
        check=True,
    )
    return out


def _compare(tmp: Path, old: Path, new: Path, *, headers: bool) -> dict:
    report = tmp / f"report-{headers}.json"
    args = ["compare", str(old), str(new), "-o", f"json={report}"]
    if headers:
        args[3:3] = ["--header", str(tmp / "a.h")]
    res = CliRunner().invoke(main, args)
    assert res.exit_code in (0, 1, 2, 4), res.output
    return json.loads(report.read_text(encoding="utf-8"))


def _causes(report: dict) -> dict[str, dict]:
    return {
        c["rule"]: c for c in (report.get("knowledge") or {}).get("probable_causes", [])
    }


@pytest.mark.parametrize("headers", [True, False], ids=["headers", "dwarf"])
def test_a_default_visibility_switch_is_named_as_the_cause(tmp_path, headers):
    old = _build(tmp_path, "old", [])
    new = _build(tmp_path, "new", ["-fvisibility=hidden"])
    report = _compare(tmp_path, old, new, headers=headers)
    cause = _causes(report)[_RULE]
    explained = {f["symbol"] for f in cause["findings"]}
    assert {"f1", "f2"} <= explained <= _HIDDEN
    assert "api" not in explained
    assert cause["consumer_outcome"] == "link_failure"
    assert cause["toolchain_scope"] in ("witnessed", "extrapolated")
    # Report-only: the findings themselves are the comparison's own.
    kinds = {(c["kind"], c["symbol"]) for c in report["changes"]}
    assert ("func_visibility_changed", "f1") in kinds


def test_one_deliberately_hidden_function_is_not_attributed(tmp_path):
    old = _build(tmp_path, "old", [])
    one_hidden = _SOURCE.replace(
        "int f1(int x)", '__attribute__((visibility("hidden"))) int f1(int x)'
    )
    new = _build(tmp_path, "new", [], one_hidden)
    report = _compare(tmp_path, old, new, headers=True)
    assert ("func_visibility_changed", "f1") in {
        (c["kind"], c["symbol"]) for c in report["changes"]
    }
    assert _RULE not in _causes(report)


# --- predictions from the DWARF producer strings ---------------------------

_ENUM_HEADER = """enum Color { RED, GREEN, BLUE };
enum Mode { M_A = 1, M_B = 300 };
struct Cfg { enum Color c; enum Mode m; int n; };
struct Pk { char c; int n; };
int use(struct Cfg *);
int pk(struct Pk *);
"""
_ENUM_SOURCE = (
    '#include "e.h"\n'
    "int use(struct Cfg *c) { return c->n; }\n"
    "int pk(struct Pk *p) { return p->n; }\n"
)


def _enum_build(tmp: Path, name: str, flags: list[str]) -> Path:
    (tmp / "e.h").write_text(_ENUM_HEADER, encoding="utf-8")
    src = tmp / f"{name}.c"
    src.write_text(_ENUM_SOURCE, encoding="utf-8")
    out = tmp / f"{name}.so"
    subprocess.run(
        ["gcc", "-g", "-shared", "-fPIC", *flags, str(src), "-o", str(out)],
        check=True,
    )
    return out


@pytest.mark.parametrize(
    ("old_flags", "new_flags", "rule", "old", "new", "confirmed"),
    [
        (
            [],
            ["-fshort-enums"],
            "layout.fshort-enums.enum-width",
            None,
            "-fshort-enums",
            {"ENUM_UNDERLYING_SIZE_CHANGED", "TYPE_SIZE_CHANGED"},
        ),
        (
            ["-fshort-enums"],
            [],
            "layout.fshort-enums.enum-width",
            "-fshort-enums",
            None,
            {"ENUM_UNDERLYING_SIZE_CHANGED", "TYPE_SIZE_CHANGED"},
        ),
        (
            [],
            ["-fpack-struct=1"],
            "layout.fpack-struct.record-size",
            None,
            "-fpack-struct=1",
            {"TYPE_SIZE_CHANGED"},
        ),
        (
            [],
            ["-funsigned-char"],
            "abi.funsigned-char.char-sign",
            None,
            "-funsigned-char",
            {"CHAR_SIGNEDNESS_CHANGED"},
        ),
        (
            ["-funsigned-char"],
            ["-fsigned-char"],
            "abi.funsigned-char.char-sign",
            "-funsigned-char",
            "-fsigned-char",
            {"CHAR_SIGNEDNESS_CHANGED"},
        ),
    ],
)
def test_a_flag_change_the_producer_recorded_is_predicted_without_build_data(
    tmp_path, old_flags, new_flags, rule, old, new, confirmed
):
    """gcc records its switches in ``DW_AT_producer``; a plain binary+DWARF
    comparison, with no build data, predicts from them. The oracle is the
    flags the test compiled with, and the source's layout: `Cfg` holds
    unfixed enums before an `int` (``-fshort-enums`` shrinks it) and `Pk` a
    `char` before an `int` (``-fpack-struct`` drops its padding, and
    ``-funsigned-char`` flips the plain `char`'s DWARF encoding)."""
    old_so = _enum_build(tmp_path, "old", old_flags)
    new_so = _enum_build(tmp_path, "new", new_flags)
    report_path = tmp_path / "r.json"
    res = CliRunner().invoke(
        main,
        [
            "compare",
            str(old_so),
            str(new_so),
            "--header",
            str(tmp_path / "e.h"),
            "-o",
            f"json={report_path}",
        ],
    )
    assert res.exit_code in (0, 1, 2, 4), res.output
    report = json.loads(report_path.read_text(encoding="utf-8"))
    (entry,) = [p for p in report["knowledge"]["predictions"] if p["rule"] == rule]
    assert entry["build_changes"] == [
        {"option": "DW_AT_producer", "old": old, "new": new}
    ]
    assert {
        p["kind"] for p in entry["predicted"] if p["outcome"] == "confirmed"
    } == confirmed


def test_unchanged_producer_flags_predict_nothing(tmp_path):
    old_so = _enum_build(tmp_path, "old", ["-fshort-enums"])
    new_so = _enum_build(tmp_path, "new", ["-fshort-enums"])
    report_path = tmp_path / "r.json"
    res = CliRunner().invoke(
        main, ["compare", str(old_so), str(new_so), "-o", f"json={report_path}"]
    )
    assert res.exit_code == 0, res.output
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert not (report.get("knowledge") or {}).get("predictions")


@pytest.mark.parametrize(
    ("old_flags", "new_flags"),
    [
        (["-fshort-enums"], ["-fshort-enums", "-gno-record-gcc-switches"]),
        (["-fshort-enums", "-gno-record-gcc-switches"], ["-fshort-enums"]),
    ],
    ids=["new-unrecorded", "old-unrecorded"],
)
def test_an_unrecorded_command_line_is_not_a_flag_change(
    tmp_path, old_flags, new_flags
):
    """Both builds used ``-fshort-enums``; one did not record its switches.
    The flag absent from that side's producer string was not removed, so no
    drift finding and no prediction may claim it was."""
    old_so = _enum_build(tmp_path, "old", old_flags)
    new_so = _enum_build(tmp_path, "new", new_flags)
    report_path = tmp_path / "r.json"
    res = CliRunner().invoke(
        main, ["compare", str(old_so), str(new_so), "-o", f"json={report_path}"]
    )
    assert res.exit_code == 0, res.output
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert "toolchain_flag_drift" not in {c["kind"] for c in report["changes"]}
    assert not (report.get("knowledge") or {}).get("predictions")


_SHAPE_HEADER = "struct Shape { virtual ~Shape(); virtual int area() const; };\n"
_SHAPE_SOURCE = (
    '#include "s.h"\nShape::~Shape() {}\nint Shape::area() const { return 0; }\n'
)


def _typeinfo_exports(lib: Path) -> set[str]:
    out = subprocess.run(
        ["nm", "-D", "--defined-only", str(lib)],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {
        line.split()[-1]
        for line in out.splitlines()
        if line.split()[-1].startswith(("_ZTI", "_ZTS"))
    }


@pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")
@pytest.mark.parametrize("headers", [True, False], ids=["headers", "dwarf"])
def test_dropping_rtti_is_predicted_and_its_typeinfo_removals_confirm_it(
    tmp_path, headers
):
    """``-fno-rtti`` drops a polymorphic class's ``_ZTI``/``_ZTS`` exports.
    The flag change is read from each side's compile database (DWARF
    extraction does not record ``-fno-rtti``). The oracle is the dynamic
    symbol table of the two libraries the test built, read with ``nm``, not
    abicheck's own reader."""
    (tmp_path / "s.h").write_text(_SHAPE_HEADER, encoding="utf-8")
    src = tmp_path / "s.cc"
    src.write_text(_SHAPE_SOURCE, encoding="utf-8")
    libs = {}
    for name, flags in (("old", []), ("new", ["-fno-rtti"])):
        libs[name] = tmp_path / f"{name}.so"
        argv = ["g++", "-g", "-shared", "-fPIC", *flags, str(src)]
        subprocess.run([*argv, "-o", str(libs[name])], check=True)
        (tmp_path / name).mkdir()
        (tmp_path / name / "compile_commands.json").write_text(
            json.dumps(
                [
                    {
                        "directory": str(tmp_path),
                        "file": str(src),
                        "arguments": [*argv, "-c", "-o", f"{name}.o"],
                    }
                ]
            ),
            encoding="utf-8",
        )

    gone = _typeinfo_exports(libs["old"]) - _typeinfo_exports(libs["new"])
    assert gone
    report_path = tmp_path / "r.json"
    args = [
        "compare",
        str(libs["old"]),
        str(libs["new"]),
        "--build-info",
        f"old={tmp_path / 'old' / 'compile_commands.json'}",
        "--build-info",
        f"new={tmp_path / 'new' / 'compile_commands.json'}",
    ]
    if headers:
        args += ["--header", str(tmp_path / "s.h")]
    res = CliRunner().invoke(main, [*args, "-o", f"json={report_path}"])
    assert res.exit_code in (0, 1, 2, 4), res.output
    report = json.loads(report_path.read_text(encoding="utf-8"))
    (entry,) = [
        p
        for p in report["knowledge"]["predictions"]
        if p["rule"] == "cxx.fno-rtti.typeinfo-exports"
    ]
    assert entry["build_changes"] == [{"option": "rtti:CXX", "old": "on", "new": "off"}]
    assert entry["predicted"] == [
        {"kind": "VAR_REMOVED_ELF_ONLY", "outcome": "confirmed"}
    ]
    removed = {
        c["symbol"] for c in report["changes"] if c["kind"] == "var_removed_elf_only"
    }
    assert removed == gone


@pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++")
def test_rtti_loss_is_named_as_the_cause_from_the_binaries_alone(tmp_path):
    """No headers, no build data: the binaries and their DWARF alone. The
    oracle is ``nm``'s view of which typeinfo exports left."""
    (tmp_path / "s.h").write_text(_SHAPE_HEADER, encoding="utf-8")
    src = tmp_path / "s.cc"
    src.write_text(_SHAPE_SOURCE, encoding="utf-8")
    libs = {}
    for name, flags in (("old", []), ("new", ["-fno-rtti"])):
        libs[name] = tmp_path / f"{name}.so"
        subprocess.run(
            ["g++", "-g", "-shared", "-fPIC", *flags, str(src), "-o", str(libs[name])],
            check=True,
        )
    gone = _typeinfo_exports(libs["old"]) - _typeinfo_exports(libs["new"])
    assert gone
    report = _compare(tmp_path, libs["old"], libs["new"], headers=False)
    cause = _causes(report)["cxx.rtti-dropped.typeinfo-exports"]
    explained = {f["symbol"] for f in cause["findings"]}
    assert gone <= explained
    assert cause["findings"][0]["symbol"].startswith("_ZTI")
    assert cause["consumer_outcome"] == "load_failure"
