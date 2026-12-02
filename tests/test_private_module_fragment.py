# SPDX-License-Identifier: Apache-2.0
"""A private definition does not add a second public symbol."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.serialization import load_snapshot
from abicheck.surface_graph import compute_surface_metrics
from abiforge.run.single_factors import run
from formal.experiments.module_exports import ModuleForm, build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="uses ELF modules"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


def test_private_definitions_preserve_public_symbol_counts(tmp_path):
    old, before = build(tmp_path / "old", (True, True, 0), "c++20", "clang++")
    moved, placed = build(
        tmp_path / "moved",
        (True, True, 3),
        "c++20",
        "clang++",
        form=ModuleForm.PRIVATE_FRAGMENT,
    )
    removed, after = build(
        tmp_path / "removed",
        (False, True, 1),
        "c++20",
        "clang++",
        form=ModuleForm.PRIVATE_FRAGMENT,
    )
    assert before == placed == (True, True)
    assert after == (False, True)
    old_client = old.parent / "binary-client.o"
    relinked = tmp_path / "relinked-client"
    for release in (moved, removed):
        run(
            ["clang++", old_client, release.parent / "libprobe.so", "-o", relinked],
            tmp_path,
        )
        run([relinked], tmp_path)

    def compare(a, b):
        report = tmp_path / "report.json"
        process = run(
            abicheck_command(
                "compare",
                a,
                b,
                "--depth",
                "headers",
                "--contract",
                "all",
                "-o",
                f"json={report}",
            ),
            tmp_path,
            check=False,
        )
        assert report.is_file(), process.stderr
        data = json.loads(report.read_text())
        kinds = {
            (row["kind"], row["symbol"], row.get("modulation_reason"))
            for row in data["changes"]
            if row["kind"] != "exported_not_public"
        }
        return process.returncode, data["verdict"], kinds

    assert compare(old, moved) == compare(moved, old) == (0, "NO_CHANGE", set())
    assert compare(moved, removed) == (
        2,
        "API_BREAK",
        {("func_removed", "entry", "declaration_removed_export_kept")},
    )
    assert compare(removed, moved) == (0, "COMPATIBLE", {("func_added", "entry", None)})
    metrics = compute_surface_metrics(load_snapshot(moved))
    assert metrics.public_functions == metrics.exported_symbols == 2
    assert [row.exported for row in metrics.header_coverage] == [2]
