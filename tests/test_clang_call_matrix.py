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
from abiforge.run import clang_packed_vectors as packed, clang_vector_spills as vectors
from abiforge.run.clang_call_matrix import audit
from abiforge.run.clang_call_verify import expected, summarize, verify


@pytest.mark.parametrize(
    "flags",
    [
        ["-march=x86-64-v3", "-mavx", "-mno-avx", "-mavx"],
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
        "-mavx2-extra",
        "-mavx512f fake",
        "-Xsycl-target-frontend=spir64",
        "-mavx",
        "-Xsycl-target-backend=spir64",
        "-mavx2",
        "-Xarch_arm64",
        "-mavx512f",
        "-Xarch_x86_64",
        "-mfma",
        "-Xarch_device",
        "-mavx512f",
        "-Xopenmp-target=spir64",
        "-mno-avx",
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
    ambiguous = match_compile_db(db, [])
    assert ambiguous.tokens == ("-m32", "-fshort-enums")
    assert ambiguous.call_options_omitted
    assert not match_compile_db(db, [], "*1.c").call_options_omitted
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
    assert len(rows) == 68 + len(vectors.PROFILES) + len(packed.PROFILES)
    assert [
        (int(r["choice"]), int(r["representative"]))
        for r in rows
        if r["family"] == "packed"
    ] == [(i, packed.representative(i)) for i in range(len(packed.PROFILES))]
    assert [
        (r["family"], int(r["choice"]), int(r["representative"]))
        for r in rows
        if r["family"].startswith("vector")
    ] == [
        (f"vector{vectors.WIDTHS[i % 3]}", i, i % 3)
        for i in range(len(vectors.PROFILES))
    ]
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


def _call_fixture(case: str, old: bool) -> tuple[list[str], str, str, str]:
    attr = "[[clang::trivial_abi]]"
    if case == "opposing":
        flags = ["--target=x86_64-linux-gnu"]
        header = f"""
    struct {attr if old else ""} A {{ A(const A&)=delete; A(A&&); ~A(){{}} long x; }};
    struct {"" if old else attr} B {{ B(const B&)=delete; B(B&&); ~B(){{}} long x,y; }};
    int mix(A,B);
    """
        body = "int mix(A a,B b){return a.x+b.x;}"
        symbol = "_Z3mix1A1B"
    elif case == "arm64":
        flags = ["--target=arm64-linux-gnu"]
        header = (
            f"struct {attr if old else ''} Box {{int x; ~Box(){{}}}}; int consume(Box);"
        )
        body = "int consume(Box b){return b.x;}"
        symbol = "_Z7consume3Box"
    else:
        flags = ["-m32", "-mregparm=1"]
        header = "int f(int);"
        body = "int f(int n){return n;}"
        symbol = "f"
    return flags, header, body, symbol


def _call_database(
    root: Path, provider: str, flags: list[str], *, cpp: bool, old: bool
) -> None:
    # The union fallback must not invent a default convention for f.
    histories = [flags, ["-m32", "-mregparm=2"]] if old and not cpp else [flags]
    entries = []
    for i, options in enumerate(histories):
        src = provider if cpp else f"other{i}.c"
        if not cpp:
            (root / src).write_text("int other;\n")
        entries.append(
            {
                "directory": str(root),
                "file": src,
                "arguments": ["clang-19", *options, "-c", src],
            }
        )
    (root / "compile_commands.json").write_text(json.dumps(entries))


@pytest.mark.integration
@pytest.mark.parametrize("case", ["conflict", "opposing", "arm64"])
def test_call_evidence_boundaries(tmp_path: Path, case: str) -> None:
    """An ambiguous database cannot establish a break, unlike a real slot swap."""
    import subprocess

    from abicheck.checker import ChangeKind, compare
    from abicheck.model.call_interface import (
        CLANG_I386_CALL_PREFIX,
        CLANG_RECORD_CALL_PREFIX,
    )
    from abiforge.checkers.compile_database import database_snapshot

    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(t) for t in ("clang-19", "ld.lld-19")
    ):
        pytest.skip("Linux AMD64 with Clang 19 and LLD 19 required")
    samples = []
    for old in (True, False):
        side = "old" if old else "new"
        root = tmp_path / side
        root.mkdir()
        cpp = case != "conflict"
        provider = "provider.cpp" if cpp else "provider.c"
        flags, header, body, symbol = _call_fixture(case, old)
        (root / "api.h").write_text(header + "\n")
        (root / provider).write_text('#include "api.h"\n' + body + "\n")
        cmd = ["clang-19", "-O2", "-g0", "-fPIC", *flags, provider]
        subprocess.run(
            [*cmd, "-fuse-ld=lld-19", "-nostdlib", "-shared", "-s", "-o", "lib.so"],
            cwd=root,
            check=True,
        )
        if cpp:
            ir = subprocess.check_output(
                [*cmd, "-S", "-emit-llvm", "-o", "-"], cwd=root, text=True
            )
            (definition,) = [
                s
                for s in ir.splitlines()
                if s.startswith("define ") and "@" + symbol + "(" in s
            ]
            assert ("(i64 " if old else "(ptr ") in definition
            if case == "opposing" and not old:
                assert definition.count("i64 ") == 2
        _call_database(root, provider, flags, cpp=cpp, old=old)
        snap = database_snapshot(root, "clang-19", cpp, side)
        samples.append(snap)
    for a, b in (samples, samples[::-1]):
        changed = {
            c.symbol
            for c in compare(a, b).changes
            if c.kind == ChangeKind.CALLING_CONVENTION_CHANGED
        }
        assert changed == ({symbol} if cpp else set())
    if not cpp:
        assert CLANG_I386_CALL_PREFIX + "f" not in (samples[0].ast_toolchain or {})
        assert (samples[1].ast_toolchain or {})[
            CLANG_I386_CALL_PREFIX + "f"
        ] == "cdecl i32 regparm(1)"
    elif case == "arm64":
        for snap in samples:
            assert CLANG_RECORD_CALL_PREFIX + "aarch64:" + symbol in (
                snap.ast_toolchain or {}
            )


@pytest.mark.parametrize(
    "flags",
    [
        ["-mavx", "-mno-avx"],
        ["-mavx512vl", "-mavx512bw"],
        ["-march=x86-64", "-march=x86-64-v3"],
    ],
)
def test_vector_fallback_retains_independent_call_history(
    tmp_path: Path, flags: list[str]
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
                        "-fclang-abi-compat=5",
                        flag,
                        "-c",
                        f"{i}.c",
                    ],
                }
                for i, flag in enumerate(flags)
            ]
        )
    )
    result = match_compile_db(db, [])
    assert result.vector_options_omitted and not result.call_options_omitted
    assert result.tokens == ("-fclang-abi-compat=5",)
    selected = match_compile_db(db, [], "*0.c")
    assert not selected.vector_options_omitted
    assert selected.tokens == ("-fclang-abi-compat=5", flags[0])


@pytest.mark.integration
@pytest.mark.timeout(600)
def test_vector_spill_database_replay(tmp_path: Path) -> None:
    from abicheck.checker import compare
    from abiforge.checkers.compile_database import database_snapshot

    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(t) for t in ("clang-19", "nm", "readelf")
    ):
        pytest.skip("Linux AMD64 with Clang 19 and binutils required")
    root = tmp_path / "short"
    root.mkdir()
    short = vectors.audit(root)
    assert short["summary"] == {"breaks": 6, "controls": 3, "changed_exports": 16}
    if os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch"):
        other = tmp_path / "full"
        other.mkdir()
        full = vectors.audit(other, full=True)
        assert full["summary"] == {"breaks": 96, "controls": 48, "changed_exports": 256}
        assert all(
            row == short["rows"][key]
            for key, row in full["rows"].items()
            if key in short["rows"]
        )

    # A fallback whose two unrelated units disagree cannot establish that a
    # provider used the default. Reuse the exact library of the matched side.
    side = root / "new1"
    known = database_snapshot(side, "clang-19", False, "new")
    assert known.ast_toolchain["clang_sysv_vector_register_bytes"] == "32"
    authoritative = side / "provider" / "compile_commands.json"
    authoritative.parent.mkdir()
    authoritative.write_bytes((side / "compile_commands.json").read_bytes())
    entries = []
    for i, flag in enumerate(("-mavx", "-mno-avx")):
        src = f"other{i}.c"
        (side / src).write_text("int other;\n")
        entries.append(
            {
                "directory": str(side),
                "file": src,
                "arguments": ["clang-19", flag, "-c", src],
            }
        )
    (side / "compile_commands.json").write_text(json.dumps(entries))
    unknown = database_snapshot(side, "clang-19", False, "old")
    assert "clang_sysv_vector_register_bytes" not in unknown.ast_toolchain
    assert not compare(unknown, known).changes
    assert not compare(known, unknown).changes

    # A matched build-info context supersedes the legacy fallback.
    matched = database_snapshot(
        side, "clang-19", False, "new", build_info=authoritative
    )
    assert matched.ast_toolchain["clang_sysv_vector_register_bytes"] == "32"

    # Explicit host choices still apply when the fallback conflicts.
    # Use the old library with its original, independently compiled flags.
    old_side = root / "old0"
    (old_side / "compile_commands.json").write_text(json.dumps(entries))
    explicit_old = database_snapshot(
        old_side, "clang-19", False, "old", options=("-mno-avx",)
    )
    explicit_new = database_snapshot(side, "clang-19", False, "new", options=("-mavx",))
    assert explicit_old.ast_toolchain["clang_sysv_vector_register_bytes"] == "16"
    assert explicit_new.ast_toolchain["clang_sysv_vector_register_bytes"] == "32"
    assert sorted(c.symbol for c in compare(explicit_old, explicit_new).changes) == [
        "pass32_0",
        "pass32_7",
    ]

    row = short["rows"]["0:1"]
    row["database"] = row["default"]
    with pytest.raises(ValueError, match="database"):
        vectors.verify_row(0, 1, row)


@pytest.mark.integration
@pytest.mark.timeout(600)
@pytest.mark.parametrize("frontend", ["clang", "castxml"])
def test_packed_vector_calls(tmp_path: Path, frontend: str) -> None:
    tools = ["clang-19", "readelf", "nm"]
    if frontend == "castxml":
        tools.append(frontend)
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(t) for t in tools
    ):
        pytest.skip(
            "Linux AMD64 with Clang 19, the selected frontend and binutils required"
        )
    short = tmp_path / "short"
    short.mkdir()
    expected = {"pairs": 36, "call_changes": 28, "changed_exports": 144}
    assert packed.audit(short, frontend) == expected
    if os.environ.get("GITHUB_EVENT_NAME") in ("schedule", "workflow_dispatch"):
        full = tmp_path / "full"
        full.mkdir()
        assert packed.audit(full, frontend, full=True) == {
            name: n * 9 for name, n in expected.items()
        }


@pytest.mark.parametrize(
    ("tokens", "selected"),
    [
        (["-Xarch_host", "-mavx"], True),
        (["-Xarch_arm64", "-mavx"], False),
        (["-Xarch_device", "-mavx512f"], False),
        (["-Xsycl-target-frontend=spir64", "-mavx"], False),
        (["-mllvm", "-mavx"], False),
        (["-include", "-mavx"], False),
        (["-msse2", "-mno-avx512f"], False),
        (["-mno-avx"], True),
        (["-march=x86-64-v3"], True),
        (["--", "-mavx"], False),
    ],
)
def test_explicit_vector_selection(tokens: list[str], selected: bool) -> None:
    from abicheck.extract.build.compile_db_flags import has_vector_selection

    assert has_vector_selection(tokens) is selected
