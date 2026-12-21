# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import json

import pytest

from abicheck.model import AbiSnapshot, Function, Param, RecordType, TypeField
from formal.experiments import phase_validation as pv


def snap(new):
    r = RecordType(
        "R",
        "struct",
        size_bits=96 if new else 64,
        fields=[
            TypeField("a", "int", offset_bits=0),
            TypeField("b", "int", offset_bits=64 if new else 32),
        ],
    )
    f = Function(
        "f",
        "f",
        "void",
        params=[
            Param("r", "R *", pointer_depth=1),
            Param("v", "int *" if new else "int", pointer_depth=int(new)),
        ],
    )
    return AbiSnapshot("lib.so", "1", types=[r], functions=[f])


def test_phase_round_trip_and_missing_extraction():
    facts = (pv.Fact("R", "b", 32, 64), pv.Fact("f", 1, 0, 1))
    assert pv.audit(snap(False), snap(True), facts) == dict(
        observations=2, detected=2, gating=2, reported=2
    )
    with pytest.raises(ValueError, match="extraction"):
        pv.audit(snap(True), snap(False), facts)


@pytest.mark.parametrize(
    "attribute",
    [
        "field_name",
        "parameter_index",
        "old_value",
        "compatibility_decision",
        "gate_contribution",
        "zero_gate",
    ],
)
def test_phase_loss_at_report(monkeypatch, attribute):
    original = pv.to_json

    def drop(result):
        data = json.loads(original(result))
        for row in data["changes"]:
            if attribute == "zero_gate":
                row["gate_contribution"] = 0
            else:
                row.pop(attribute, None)
        return json.dumps(data)

    monkeypatch.setattr(pv, "to_json", drop)
    with pytest.raises(ValueError, match="report:"):
        pv.audit(
            snap(False), snap(True), (pv.Fact("R", "b", 32, 64), pv.Fact("f", 1, 0, 1))
        )


def test_lost_raw_finding(monkeypatch):
    run = pv.registry.run_all

    def omit(*args, **kwargs):
        changes, results = run(*args, **kwargs)
        return [c for c in changes if c.kind.value != pv.DEPTH], results

    monkeypatch.setattr(pv.registry, "run_all", omit)
    with pytest.raises(ValueError, match="detect:"):
        pv.audit(
            snap(False), snap(True), (pv.Fact("R", "b", 32, 64), pv.Fact("f", 1, 0, 1))
        )


@pytest.mark.parametrize(
    ("stage", "remove_field"),
    [("snapshot round trip", False), ("snapshot round trip", True), ("policy", False)],
)
def test_intermediate_values_cannot_disappear(stage, remove_field, monkeypatch):
    if stage == "snapshot round trip":
        restore = pv.snapshot_from_dict

        def misread(data):
            restored = restore(data)
            fields = restored.declarations.types[0].fields
            if remove_field:
                fields.pop(1)
            else:
                fields[1].offset_bits = 128
            return restored

        monkeypatch.setattr(pv, "snapshot_from_dict", misread)
    else:
        compare = pv.compare_snapshots

        def damage(*args):
            result = compare(*args)
            result.changes[:] = [c for c in result.changes if c.kind.value != pv.DEPTH]
            return result

        monkeypatch.setattr(pv, "compare_snapshots", damage)
    with pytest.raises(ValueError, match=stage):
        pv.audit(
            snap(False), snap(True), (pv.Fact("R", "b", 32, 64), pv.Fact("f", 1, 0, 1))
        )


def test_snapshot_files_and_missing_expected_rule(tmp_path, capsys):
    paths = [tmp_path / name for name in ("old.json", "new.json", "facts.json")]
    for i in range(2):
        paths[i].write_text(json.dumps(pv.snapshot_to_dict(snap(bool(i)))))
    facts = [
        dict(symbol="R", slot="b", old=32, new=64),
        dict(symbol="f", slot=1, old=0, new=1),
    ]
    paths[2].write_text(json.dumps(facts))
    pv.main(list(map(str, paths)))
    assert json.loads(capsys.readouterr().out)["reported"] == 2
    paths[2].write_text(json.dumps(facts[:1]))
    with pytest.raises(SystemExit) as err:
        pv.main(list(map(str, paths)))
    assert err.value.code == 2
    assert "detect: unexpected finding" in capsys.readouterr().err
