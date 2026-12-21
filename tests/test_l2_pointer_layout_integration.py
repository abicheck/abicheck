# SPDX-License-Identifier: Apache-2.0
"""An unchanged public record and a displaced read in stripped ELF."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.checker import ChangeKind, Verdict, compare
from abicheck.serialization import load_snapshot, save_snapshot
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


def _build(root: Path, pack: int, member: str = "count") -> Path:
    root.mkdir()
    (root / "api.h").write_text(
        "struct Cell { char id; unsigned count; unsigned other; };\n"
        "unsigned get_count(const struct Cell *p);\n",
        encoding="utf-8",
    )
    so = root / "libcell.so"
    flags = [f"-fpack-struct={pack}"] if pack else []
    subprocess.run(
        [
            "gcc",
            "-std=c17",
            "-O2",
            "-s",
            "-g0",
            "-fPIC",
            "-shared",
            *flags,
            "-x",
            "c",
            "-",
            "-o",
            str(so),
        ],
        input='#include "api.h"\nunsigned get_count(const struct Cell *p) { return p->'
        + member
        + "; }\n",
        cwd=root,
        text=True,
        check=True,
        timeout=30,
    )
    return so


@pytest.mark.parametrize("backend", ["castxml", "clang"])
@pytest.mark.parametrize("pack", [1, 2])
def test_live_and_stored_getter_risk(tmp_path: Path, backend: str, pack: int) -> None:
    if not shutil.which(backend):
        pytest.skip(f"{backend} unavailable")
    old = _build(tmp_path / "old", 0)
    new = _build(tmp_path / "new", pack)
    control = _build(tmp_path / "control", 0, "other")
    a, b, c = [
        run_dump(
            so,
            "elf",
            [so.parent / "api.h"],
            version=so.parent.name,
            public_headers=[so.parent / "api.h"],
            lang="c",
            lang_explicit=True,
            frontend=backend,
        )
        for so in (old, new, control)
    ]
    assert not compare(a, c).changes
    assert compare(a, b).verdict == Verdict.COMPATIBLE_WITH_RISK
    paths = [tmp_path / "v1.json", tmp_path / "v2.json"]
    save_snapshot(a, paths[0])
    save_snapshot(b, paths[1])
    for first, second in (paths, paths[::-1]):
        result = compare(load_snapshot(first), load_snapshot(second))
        assert result.verdict == Verdict.COMPATIBLE_WITH_RISK
        (finding,) = result.changes
        assert (finding.kind, finding.symbol, finding.field_name) == (
            ChangeKind.LAYOUT_BUILD_CONFIG_UNVERIFIED,
            "Cell",
            "count",
        )
        assert finding.affected_symbols == ["get_count"]
    report, summary = tmp_path / "report.json", tmp_path / "summary.json"
    proc = subprocess.run(
        abicheck_command(
            "compare",
            str(paths[0]),
            str(paths[1]),
            "-o",
            f"json={report}",
            "-o",
            f"summary-json={summary}",
        ),
        capture_output=True,
        text=True,
        timeout=90,
    )
    assert proc.returncode == 0, proc.stderr
    doc = json.loads(report.read_text())
    assert doc["verdict"] == "COMPATIBLE_WITH_RISK"
    (change,) = doc["changes"]
    assert change["kind"] == "layout_build_config_unverified"
    assert (
        "Cell.count" in change["description"] and "get_count" in change["description"]
    )
    assert f"4 to {pack} bytes" in change["description"]
    gate = json.loads(summary.read_text())["gate"]
    assert gate["passed"] is True and gate["exit_code"] == 0
