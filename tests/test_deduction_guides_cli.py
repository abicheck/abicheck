# SPDX-License-Identifier: Apache-2.0
"""Exercise frozen CTAD consumers and the analyzer's stored header snapshots."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest

from abicheck.compare.deduction_guides import diff_deduction_guides
from abicheck.model.snapshot import AbiSnapshot
from abiforge.model.consumer_witnesses import PROJECT_CONTROLS
from abiforge.model.single_factors import HEADERS

CASES = (
    ("deduction-guide", True),
    ("remove-deduction-guide", True),
    ("rename-deduction-guide-parameter", False),
    ("tighten-deduction-guide-constraint", True),
    ("make-deduction-guide-explicit", True),
    ("rename-constrained-deduction-guide-parameter", False),
    ("make-deduction-guide-conditionally-implicit", False),
)


def test_old_guide_snapshot_still_compares_observed_signatures():
    old = AbiSnapshot(
        "lib.so",
        "1",
        cxx_deduction_guides={"S: auto () -> S<int>": "S"},
        fact_generations=(142, 7, 0),
    )
    new = AbiSnapshot(
        "lib.so",
        "2",
        cxx_deduction_guides={"S: auto () -> S<int>\n  explicit": "S"},
    )
    assert diff_deduction_guides(old, new) == []
    new.cxx_deduction_guides = {"S: auto () -> S<long>\n  explicit": "S"}
    assert [change.symbol for change in diff_deduction_guides(old, new)] == ["S"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("case", "changes"), CASES)
def test_deduction_guides_from_saved_headers(tmp_path, backend, case, changes):
    compiler = shutil.which("clang++")
    if compiler is None or (backend == "castxml" and shutil.which("castxml") is None):
        pytest.skip(f"requires clang++ and the {backend} header backend")

    edit = next(edit for edit in HEADERS if edit.name == case)
    standard = "c++20" if edit.since >= 2020 else "c++17"
    paths = []
    for side, source in (("old", edit.before), ("new", edit.after)):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.hpp"
        header.write_text(source, encoding="utf-8")
        clients = [(edit.client, side == "old" or not changes)]
        if case in PROJECT_CONTROLS:
            clients.append((PROJECT_CONTROLS[case], True))
        for body, compiles in clients:
            build = subprocess.run(
                [
                    compiler,
                    f"-std={standard}",
                    "-pedantic-errors",
                    "-fsyntax-only",
                    "-x",
                    "c++",
                    "-",
                ],
                input=f'#include "{header}"\n{body}\n',
                text=True,
                capture_output=True,
                check=False,
            )
            assert (build.returncode == 0) == compiles, build.stderr

        snapshot = root / "snapshot.json"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "abicheck",
                "dump",
                "-H",
                str(header),
                "--set",
                f"compile.frontend={backend}",
                "--set",
                "compile.lang=c++",
                "--set",
                f"compile.std={standard}",
                "-o",
                str(snapshot),
            ],
            check=True,
        )
        paths.append(snapshot)

    report = tmp_path / "report.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "abicheck",
            "compare",
            *map(str, paths),
            "-o",
            f"json={report}",
        ],
        check=False,
    )
    rows = json.loads(report.read_text())["changes"]
    if changes:
        assert "deduction_guide_set_changed" in {row["kind"] for row in rows}
    findings = [row for row in rows if row["kind"] == "deduction_guide_set_changed"]
    assert [row["symbol"] for row in findings] == (["S"] if changes else [])
