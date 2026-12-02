# SPDX-License-Identifier: Apache-2.0
"""Track the exact type and value of size-suffixed constants separately."""

from __future__ import annotations

import json
import platform
import shutil
import sys
from dataclasses import replace

import pytest

from abicheck.model.fact import Fact
from abicheck.model.identity import EntityId, EntityKind, Namespace
from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model.size_suffix import expected_pair
from abiforge.run.single_factors import run
from formal.experiments.size_suffix import assert_literal, capture
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        (sys.platform, platform.machine()) != ("linux", "x86_64"),
        reason="uses LP64 ELF fixtures",
    ),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("g++", "clang", "nm")),
        reason="requires GCC, Clang and binutils",
    ),
]


@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_size_suffixed_integer_survives_saved_compare(tmp_path, backend):
    if backend == "castxml" and shutil.which(backend) is None:
        pytest.skip("requires CastXML")
    flag = "-std=c++23"
    for compiler in ("g++", "clang"):
        probe = run(
            [compiler, flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
            tmp_path,
            "int main() { return 1z; }\n",
            check=False,
        )
        if probe.returncode:
            pytest.skip(f"{compiler} does not support the C++23 size suffix")

    values = {
        "unsigned": ("17uz", ("unsigned long", 17)),
        "equivalent": ("(+021zU)", ("unsigned long", 17)),
        "signed": ("17z", ("long", 17)),
        "negative": ("-(1Z)", ("long", -1)),
        "max": ("0xffff'ffff'ffff'ffffuz", ("unsigned long", (1 << 64) - 1)),
    }
    snapshots = {}
    for label, (expression, observed) in values.items():
        root = tmp_path / label
        snapshots[label] = capture(root, expression, observed, flag, "g++", backend)
        assert_literal(root, "clang", flag, observed)

    def check(old, new):
        out = tmp_path / "compare.json"
        compared = run(
            abicheck_command(
                "compare",
                snapshots[old],
                snapshots[new],
                "--depth",
                "headers",
                "--contract",
                "all",
                "-o",
                f"json={out}",
            ),
            tmp_path,
            check=False,
        )
        verdict, findings = expected_pair(values[old][1], values[new][1], backend)
        exits = {
            "NO_CHANGE": 0,
            "COMPATIBLE_WITH_RISK": 0,
            "API_BREAK": 2,
            "BREAKING": 4,
        }
        data = json.loads(out.read_text())
        actual = sorted(
            (c["kind"], c["symbol"], c["old_value"], c["new_value"])
            for c in data["changes"]
        )
        assert (data["verdict"], actual) == (verdict, sorted(findings))
        assert compared.returncode == exits[verdict], compared.stderr

    for old, new in (
        ("unsigned", "signed"),
        ("signed", "unsigned"),
        ("unsigned", "equivalent"),
        ("signed", "negative"),
        ("unsigned", "max"),
        ("max", "unsigned"),
    ):
        check(old, new)

    snap = load_snapshot(snapshots["unsigned"])
    assert snap.semantic_ir is not None
    legacy_occurrences = dict(snap.semantic_ir.occurrences)
    amount = EntityId((Namespace("fixture"),), EntityKind.CONSTANT, "amount")
    (of_amount,) = (occ for occ in legacy_occurrences if occ.entity_id == amount)
    fact = legacy_occurrences[of_amount].resolved_integer_value
    assert fact.is_present and fact.value == 17
    legacy_occurrences[of_amount] = replace(
        legacy_occurrences[of_amount], resolved_integer_value=Fact.not_collected()
    )
    snap.semantic_ir = replace(snap.semantic_ir, occurrences=legacy_occurrences)
    snapshots["legacy"] = tmp_path / "legacy.json"
    values["legacy"] = values["unsigned"]
    save_snapshot(snap, snapshots["legacy"])
    check("legacy", "unsigned")
