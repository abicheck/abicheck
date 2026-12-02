# SPDX-License-Identifier: Apache-2.0
"""Compare direct jump targets in saved Clang source snapshots."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model.labels import SUBJECT, header, observation, trailing_control
from abiforge.run.single_factors import run
from formal.experiments.labels import build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF providers"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("g++", "clang", "nm")),
        reason="requires GCC, Clang and binutils",
    ),
]


def test_label_targets_survive_saved_source_compare(tmp_path):
    standard = "c++23"
    for compiler in ("g++", "clang"):
        probe = run(
            [
                compiler,
                "-std=c++23",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            tmp_path,
            "void f() { goto end; end: }",
            check=False,
        )
        if probe.returncode:
            pytest.skip(f"{compiler} does not accept C++23 trailing labels")

    def instance(name, state):
        return build(
            tmp_path / name, header(state), observation(state), standard, "g++"
        )[0]

    old = instance("old", (0, 0, 0))
    jump = instance("jump", (1, 0, 0))
    renamed = instance("renamed", (0, 0, 1))
    same_statement = instance("alias", (0, 0, 2))
    trailing_labels = instance("trailing", (0, 0, 3))
    implicit_null = build(
        tmp_path / "implicit_null", trailing_control(False), (6, 5), standard, "g++"
    )[0]
    explicit_null = build(
        tmp_path / "explicit_null", trailing_control(True), (6, 5), standard, "g++"
    )[0]

    def compare(before, after):
        out = tmp_path / "report.json"
        run(
            abicheck_command(
                "compare",
                before,
                after,
                "--depth",
                "source",
                "--contract",
                "all",
                "-o",
                f"json={out}",
            ),
            tmp_path,
        )
        data = json.loads(out.read_text())
        return data["verdict"], [(c["kind"], c["symbol"]) for c in data["changes"]]

    expected = "COMPATIBLE_WITH_RISK", [("inline_body_changed", SUBJECT)]
    assert compare(old, jump) == expected
    assert compare(jump, old) == expected
    for equivalent in (renamed, same_statement, trailing_labels):
        assert compare(old, equivalent) == ("NO_CHANGE", [])
    assert compare(implicit_null, explicit_null) == ("NO_CHANGE", [])

    snap = load_snapshot(old)
    assert snap.build_source is not None and snap.build_source.source_abi is not None
    snap.build_source.source_abi.coverage["fact_set"]["producer_version"] = "0.21"
    legacy = tmp_path / "legacy.json"
    save_snapshot(snap, legacy)
    _, findings = compare(legacy, jump)
    kinds = {kind for kind, _ in findings}
    assert "source_fact_coverage_incomplete" in kinds
    assert "inline_body_changed" not in kinds
