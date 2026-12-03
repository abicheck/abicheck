# SPDX-License-Identifier: Apache-2.0
"""Compiler-evaluated floating user-defined literal contracts survive storage."""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import replace

import pytest

from abicheck.model.fact import Fact
from abicheck.model.semantic_ir import SemanticIR
from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model.floating_user_literal import SUBJECT
from abiforge.run.single_factors import run
from formal.experiments.floating_user_literal import build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF releases"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("g++", "clang", "nm")),
        reason="requires GCC, Clang and binutils",
    ),
]


@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_operator_body_change_survives_saved_compare(tmp_path, backend):
    if backend == "castxml" and shutil.which(backend) is None:
        pytest.skip("requires CastXML")
    paths = {}
    for label, state in (
        ("old", (4, 2, "decimal")),
        ("body", (8, 2, "decimal")),
        ("argument", (8, 3, "decimal")),
        ("spelling", (8, 2, "alternate")),
    ):
        paths[label], _ = build(tmp_path / label, state, "c++23", "g++", backend)

    new_root = tmp_path / "body"
    warm = snapshot(
        new_root / "libprobe.so",
        [new_root / "api.hpp"],
        version="1",
        is_cxx=True,
        backend=backend,
        gcc_options="-std=c++23",
    )
    save_snapshot(warm, paths["body"])

    def check(old, new, values):
        report = tmp_path / f"{old}-{new}.json"
        result = run(
            abicheck_command(
                "compare",
                paths[old],
                paths[new],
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
        data = json.loads(report.read_text(encoding="utf-8"))
        assert result.returncode == (2 if values else 0), data["changes"]
        assert data["verdict"] == ("API_BREAK" if values else "NO_CHANGE")
        assert [
            (change["symbol"], change["old_value"], change["new_value"])
            for change in data["changes"]
            if change["kind"] == "constant_changed"
        ] == ([(SUBJECT, *values)] if values else [])

    check("old", "body", ("2", "4"))
    check("body", "old", ("4", "2"))
    check("body", "argument", ("4", "6"))
    check("body", "spelling", None)

    legacy = load_snapshot(paths["old"])
    assert legacy.semantic_ir is not None
    assert {
        entity.resolved_integer_value.value
        for entity in legacy.semantic_ir.occurrences.values()
        if entity.resolved_integer_value.is_present
    } == {2}
    legacy.semantic_ir = SemanticIR(
        occurrences={
            occurrence: replace(entity, resolved_integer_value=Fact.not_collected())
            for occurrence, entity in legacy.semantic_ir.occurrences.items()
        }
    )
    paths["legacy"] = tmp_path / "legacy.json"
    save_snapshot(legacy, paths["legacy"])
    # Clang 18 includes a folded ConstantExpr value in the raw fingerprint.
    # Clang 19 emits the expression without that value. A one-sided evaluated
    # fact must fall back to the raw evidence the two snapshots actually share.
    before, after = (
        legacy.declarations.constants.get(SUBJECT),
        warm.declarations.constants.get(SUBJECT),
    )
    values = (
        (before, after)
        if before is not None and after is not None and before != after
        else None
    )
    check("legacy", "body", values)
    check("legacy", "old", None)
