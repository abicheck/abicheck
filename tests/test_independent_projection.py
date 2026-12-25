# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import ast
import inspect

import pytest

from formal.experiments import projection


def test_verifier_has_no_project_dependencies():
    tree = ast.parse(inspect.getsource(projection))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            assert node.level == 0 and node.module in {
                "__future__",
                "functools",
                "pathlib",
                "typing",
            }
        if isinstance(node, ast.Import):
            assert all(alias.name == "json" for alias in node.names)


@pytest.mark.parametrize(
    "identity,probe,kind,symbol,slot,key,new",
    [
        (
            "E10/0/both",
            {"old": [[0], 1, 1], "new": [[0, 1], 2, 1]},
            "type_field_offset_changed",
            "s0",
            "field_name",
            "f0",
            "8",
        ),
        (
            "E13/3/both",
            None,
            "param_pointer_level_changed",
            "f3",
            "parameter_index",
            0,
            "1",
        ),
    ],
)
def test_projection_ignores_issuer_conclusion(
    identity, probe, kind, symbol, slot, key, new
):
    fact = {
        "kind": kind,
        "severity": "breaking",
        "compatibility_decision": "BREAKING",
        "symbol": symbol,
        slot: key,
        "old_value": "0",
        "new_value": new,
    }
    evidence = {"report": [fact], "probe": probe}
    record = {"id": identity, "evidence": evidence, "result": {"verified": True}}
    projection.verify(record)
    for report in (
        [],
        [fact, fact],
        [{**fact, slot: False}],
        [{**fact, slot: "wrong"}],
        [{**fact, "old_value": new, "new_value": "0"}],
        [{**fact, "symbol": "foreign"}],
        [{**fact, "compatibility_decision": "COMPATIBLE"}],
    ):
        evidence["report"] = report
        with pytest.raises(ValueError, match="projection"):
            projection.verify(record)


def test_retype_does_not_imply_movement():
    evidence = {"report": [], "probe": {"old": [[0], 1, 1], "new": [[0], 2, 2]}}
    record = {"id": "E16/0/dwarf", "evidence": evidence}
    projection.verify(record)
    evidence["probe"]["old"][0][0] = False
    with pytest.raises(ValueError, match="layout"):
        projection.verify(record)


def test_call_bit_decides_the_severity_of_every_pointer_depth_edit():
    # The oracle is Lean's exported call bit (row[4]), read here directly.
    # Both values must occur, or one severity would go untested.
    seen = set()
    for index, row in enumerate(projection._rows("E13")):
        depths = projection._depths(row)
        if not depths:
            continue
        right, wrong = (
            ("api_break", "breaking") if row[4] else ("breaking", "api_break")
        )
        seen.add(right)

        def record(severity):
            report = [
                {
                    "kind": projection.DEPTH,
                    "severity": severity,
                    "compatibility_decision": severity.upper(),
                    "symbol": f"f{index}",
                    "parameter_index": slot,
                    "old_value": old,
                    "new_value": new,
                }
                for slot, (old, new) in depths.items()
            ]
            return {"id": f"E13/{index}/both", "evidence": {"report": report}}

        projection.verify(record(right))
        with pytest.raises(ValueError, match="projection"):
            projection.verify(record(wrong))
    assert seen == {"breaking", "api_break"}
