# SPDX-License-Identifier: Apache-2.0
"""A missing C entry point on stripped ELF still breaks an existing client."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.model import AbiSnapshot
from abicheck.model.debug_evidence import NO_DEBUG_INFO_EVIDENCE, debug_info_evidence
from abicheck.serialization import save_snapshot
from abicheck.workflows.dump.native import run_dump
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        (platform.system(), platform.machine()) != ("Linux", "x86_64")
        or not shutil.which("gcc"),
        reason="requires Linux x86-64 GCC",
    ),
]


def _build(root: Path, backend: str, *names: str, arg: str = "unsigned") -> AbiSnapshot:
    root.mkdir()
    header = root / "api.h"
    header.write_text(
        "".join(f"unsigned {name}({arg} n);\n" for name in names), encoding="utf-8"
    )
    source = '#include "api.h"\n' + "".join(
        f"unsigned {name}({arg} n) {{"
        "unsigned s=5, count=(unsigned)n;"
        "for (unsigned i=0; i<count; ++i) s += (i*count) ^ (i+s);"
        "return s; }\n"
        for name in names
    )
    so = root / "libcalc.so"
    subprocess.run(
        [
            "gcc",
            "-std=c17",
            "-O2",
            "-s",
            "-g0",
            "-fPIC",
            "-shared",
            "-x",
            "c",
            "-",
            "-o",
            str(so),
        ],
        cwd=root,
        input=source,
        text=True,
        check=True,
        timeout=30,
    )
    snap = run_dump(
        so,
        "elf",
        [header],
        version=root.name,
        public_headers=[header],
        lang="c",
        lang_explicit=True,
        frontend=backend,
    )
    assert debug_info_evidence(snap) == NO_DEBUG_INFO_EVIDENCE
    assert snap.ast_producer == backend
    return snap


def _run_client(exe: Path, root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(exe)],
        cwd=root,
        capture_output=True,
        text=True,
        env={"LD_LIBRARY_PATH": str(root)},
        timeout=30,
    )


@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_declared_rename_keeps_the_missing_export(tmp_path: Path, backend: str) -> None:
    if not shutil.which(backend):
        pytest.skip(f"{backend} unavailable")
    old = _build(tmp_path / "old", backend, "score")
    new = _build(tmp_path / "new", backend, "lib_score")
    different = _build(tmp_path / "different", backend, "lib_score", arg="int")
    retained = _build(tmp_path / "retained", backend, "score", "lib_score")
    unrelated = _build(tmp_path / "unrelated", backend, "price")
    ambiguous = _build(tmp_path / "ambiguous", backend, "a_score", "b_score")
    # The C cast makes the machine code identical despite the signature change.
    fingerprint = old.elf.symbol_map["score"].code_hash
    assert (
        fingerprint and fingerprint == different.elf.symbol_map["lib_score"].code_hash
    )
    assert fingerprint == unrelated.elf.symbol_map["price"].code_hash
    for control in (different, unrelated, ambiguous):
        result = compare(old, control)
        assert result.verdict == Verdict.BREAKING
        assert any(
            c.kind == ChangeKind.FUNC_REMOVED and c.symbol == "score"
            for c in result.changes
        )
        assert all(c.kind != ChangeKind.FUNC_LIKELY_RENAMED for c in result.changes)
    result = compare(old, retained)
    assert result.verdict == Verdict.COMPATIBLE
    assert all(
        c.kind not in (ChangeKind.FUNC_REMOVED, ChangeKind.FUNC_LIKELY_RENAMED)
        for c in result.changes
    )

    exe = tmp_path / "consumer"
    subprocess.run(
        ["gcc", "-x", "c", "-", "-L.", "-lcalc", "-o", str(exe)],
        input='#include "api.h"\nint main(void) { return score(0) != 5; }',
        cwd=tmp_path / "old",
        text=True,
        check=True,
        timeout=30,
    )
    assert _run_client(exe, tmp_path / "old").returncode == 0
    assert _run_client(exe, tmp_path / "retained").returncode == 0
    failure = _run_client(exe, tmp_path / "new")
    assert failure.returncode != 0 and "score" in failure.stderr

    first, second = tmp_path / "v1.json", tmp_path / "v2.json"
    save_snapshot(old, first)
    save_snapshot(new, second)
    report, summary = tmp_path / "report.json", tmp_path / "summary.json"
    proc = subprocess.run(
        abicheck_command(
            "compare",
            first,
            second,
            "-o",
            f"json={report}",
            "-o",
            f"summary-json={summary}",
        ),
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 4, proc.stderr
    doc = json.loads(report.read_text())
    assert doc["verdict"] == "BREAKING"
    gate = json.loads(summary.read_text())["gate"]
    assert gate["passed"] is False and gate["exit_code"] == 4
    assert {(c["kind"], c["symbol"]) for c in doc["changes"]} >= {
        ("func_removed", "score"),
        ("func_added", "lib_score"),
        ("func_likely_renamed", "score"),
    }
    (rename,) = [c for c in doc["changes"] if c["kind"] == "func_likely_renamed"]
    assert (rename["old_value"], rename["new_value"]) == ("score", "lib_score")
