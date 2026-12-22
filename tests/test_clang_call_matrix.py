# SPDX-License-Identifier: Apache-2.0
"""F8. Match direct flags, compile-database replay, Lean and actual caller/callee code."""

from __future__ import annotations

import csv
import json
import os
import platform
from pathlib import Path
from shutil import which

import pytest

from abicheck.buildsource.abi_flags import is_abi_relevant_flag
from abicheck.workflows.artifact.compile_db_match import match_compile_db
from abiforge.model.clang_call_matrix import FAMILIES, REGISTERS
from abiforge.run.clang_call_matrix import audit
from abiforge.run.clang_call_verify import expected, summarize, verify


@pytest.mark.parametrize(
    "flags",
    [
        ["-mregparm=1", "-mrtd", "-mregparm=3", "-mno-rtd", "-mregparm=1", "-mrtd"],
        [
            "-fclang-abi-compat=4.0",
            "-fclang-abi-compat=latest",
            "-fclang-abi-compat=4.0",
        ],
        [
            "-freg-struct-return",
            "-fpcc-struct-return",
            "-malign-double",
            "-mno-align-double",
        ],
        ["-mlong-double-64", "-mlong-double-128", "-mlong-double-80"],
        ["-fdefine-target-os-macros", "-fno-define-target-os-macros"],
    ],
)
def test_call_options_roundtrip(tmp_path: Path, flags: list[str]) -> None:
    header = tmp_path / "api.h"
    header.write_text("int f(int);\n")
    src = tmp_path / "unit.c"
    src.write_text('#include "api.h"\n')
    db = tmp_path / "compile_commands.json"
    arguments = [
        "clang",
        "-Xsycl-target-frontend=spir64",
        "-mregparm=2",
        "-mregparm=30",
        "-mrtd-extra",
        "-fclang-abi-compat=4.0 fake",
        "-fplugin=no.so",
        "-Xassembler",
        "-mrtd",
        "-mllvm",
        "-mrtd",
        "-Xlinker",
        "-mregparm=2",
        "-c",
        *flags,
        "--",
        src.name,
        "-mregparm=2",
    ]
    entry = {"directory": str(tmp_path), "file": src.name, "arguments": arguments}
    db.write_text(json.dumps([entry]))
    match = match_compile_db(db, [header])
    assert match.matched and match.tokens == tuple(flags)
    assert all(is_abi_relevant_flag(flag) for flag in flags)
    # An identical fallback history must retain the final repeated switch.
    db.write_text(json.dumps([entry, entry]))
    assert match_compile_db(db, []).tokens == tuple(flags)


def test_conflicting_fallback_does_not_invent_a_call(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    db = tmp_path / "compile_commands.json"
    db.write_text(
        json.dumps(
            [
                {
                    "directory": str(tmp_path),
                    "file": f"{i}.c",
                    "arguments": [
                        "clang",
                        "-m32",
                        "-fshort-enums",
                        f"-mregparm={i}",
                        "-c",
                        f"{i}.c",
                    ],
                }
                for i in (1, 2)
            ]
        )
    )
    assert match_compile_db(db, []).tokens == ("-m32", "-fshort-enums")
    assert "Conflicting ABI options" in caplog.text
    assert match_compile_db(db, [], "*1.c").tokens == (
        "-m32",
        "-fshort-enums",
        "-mregparm=1",
    )


def test_lean_call_minima() -> None:
    table = Path(__file__).resolve().parents[1] / "formal/fixtures/clang_calls.csv"
    with table.open() as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 68
    for n, symbol in enumerate(REGISTERS.symbols, 1):
        values = [expected(REGISTERS, i)[symbol] for i in range(16)]
        selected = [values.index(v) for v in values]
        assert len(set(selected)) == (3, 5, 7, 8)[n - 1]
        assert [
            int(row["representative"])
            for row in rows
            if row["family"] == "i386" and int(row["arity"]) == n
        ] == selected
    for f in FAMILIES:
        if f.name == "destructor":
            continue
        coordinates = ("i386", "4") if f == REGISTERS else ("deleted", "0")
        choices = [
            (int(r["choice"]), int(r["representative"]))
            for r in rows
            if (r["family"], r["arity"]) == coordinates
        ]
        assert choices == [(i, f.representative(i)) for i in f.indices(True)]
        assert {r for _, r in choices} == set(f.indices(False))


@pytest.mark.integration
@pytest.mark.abiforge_full
@pytest.mark.timeout(1200)
def test_directed_linux_calls(tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(t) for t in ("clang-19", "ld.lld-19", "nm", "readelf")
    ):
        pytest.skip("Linux AMD64 with Clang 19, LLD 19 and binutils required")

    def run(full: bool):
        path = tmp_path / ("full builds" if full else "short builds")
        path.mkdir()
        report = audit(path, full=full)
        report["summary"] = summarize(report)
        return json.loads(json.dumps(report))

    short = run(False)
    verify(short)
    assert sum(r["comparisons"] for r in short["summary"].values()) == 76
    assert sum(r["breaks"] for r in short["summary"].values()) == 62
    if os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch"):
        full = run(True)
        verify(short, full)
        assert sum(r["breaks"] for r in full["summary"].values()) == 242
        assert sum(r["controls"] for r in full["summary"].values()) == 50
        full["families"]["registers"]["builds"]["old8"]["sha256"] = "a" * 64
        with pytest.raises(ValueError, match="aliased provider"):
            verify(full)

    registers = short["families"]["registers"]
    row = registers["rows"]["0:1"]
    actual = row["database"]
    row["database"] = row["default"]
    with pytest.raises(ValueError, match="compile database"):
        verify(short)
    row["database"] = actual
    row["matched"]["findings"][0][1] = "fixed"
    with pytest.raises(ValueError, match="misattributed"):
        verify(short)
    registers["builds"]["old0"]["client"]["sum"] = "cdecl ptr"
    with pytest.raises(ValueError, match="witness"):
        verify(short)
