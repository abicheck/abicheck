# SPDX-License-Identifier: Apache-2.0
"""Exercise campaign invariants on the actual bounded spaces without compilers."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from formal.experiments import (
    layout_fragment,
    offset_campaign as campaign,
    record_edit_fragment,
)


@pytest.mark.parametrize("fragment", ["E10", "E16"])
def test_generated_sources_and_model_projection(fragment: str, tmp_path: Path) -> None:
    mod = layout_fragment if fragment == "E10" else record_edit_fragment
    data = mod.load_export()
    rows = data["rows"]
    if fragment == "E10":
        layout_fragment._write_sources(tmp_path, rows)
    else:
        record_edit_fragment._write_sources(
            tmp_path, rows, record_edit_fragment.controls()
        )
    campaign.check_sources(tmp_path, fragment, rows, data["gen_fnv1a64"])
    # This is a model-only check, not evidence of a compiler run.
    model = {side: {str(r["id"]): r[side] for r in rows} for side in ("old", "new")}
    for row in rows:
        before, after = campaign.layouts(row, model)[0]
        moved = {
            key for key in before.keys() & after.keys() if before[key] != after[key]
        }
        expected = data["classes"][row["class"]]["findings"]
        assert moved == {
            f.split(":")[1]
            for f in expected
            if f.startswith("type_field_offset_changed:")
        }
    with pytest.raises(ValueError, match="coverage"):
        campaign.check_sources(
            tmp_path, fragment, rows[:-1] + [rows[0]], data["gen_fnv1a64"]
        )
    (tmp_path / "new.h").write_text("struct unexpected;", encoding="utf-8")
    with pytest.raises(ValueError, match="new.h differs"):
        campaign.check_sources(tmp_path, fragment, rows, data["gen_fnv1a64"])


def test_offsets_are_directed_bits_and_follow_field_identity() -> None:
    row = {
        "id": 42,
        "old_body": "unsigned int f0; int f1;",
        "new_body": "int f1; unsigned int f0;",
        "old": [[0, 4], 8, 4],
        "new": [[0, 4], 8, 4],
    }
    observations = {side: {"42": row[side]} for side in ("old", "new")}
    before, after = campaign.layouts(row, observations)[1]
    assert before == {"f0": 0, "f1": 32}
    assert after == {"f0": 32, "f1": 0}
    observations["new"]["42"] = [[0, 8], 12, 4]
    with pytest.raises(ValueError, match="s42 new"):
        campaign.layouts(row, observations)


def test_clients_reject_duplicates_and_roundtrip_nan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(record_edit_fragment, "_compare", lambda *args: (4, {}))
    clients = {
        side: {
            (0, 0): ["00"],
            (0, 1): ["01"],
            ("W", 0, 0): {0: math.nan},
            ("W", 0, 1): {0: 1.25},
        }
        for side in ("old", "new")
    }
    campaign.finish_edit(tmp_path, "gcc", clients)
    data = json.loads((tmp_path / "clients.json").read_text(encoding="utf-8"))
    got = campaign.client_observations(data, 1)
    assert math.isnan(got["new"]["W", 0, 0][0])
    assert got["old"]["W", 0, 1][0] == 1.25
    data["old"][1] = data["old"][0]
    with pytest.raises(ValueError, match="multiplicity"):
        campaign.client_observations(data, 1)


def test_wrong_typed_offset_fails_even_when_description_matches() -> None:
    row = {"id": 5}
    cls = {"findings": ["type_field_offset_changed:f0"], "verdict": "breaking"}
    layouts = [{"f0": 0}, {"f0": 8}]
    change = {
        "symbol": "s5",
        "field_name": "f0",
        "kind": "type_field_offset_changed",
        "description": "Field offset changed: s5::f0 (0 → 8 bits)",
        "severity": "breaking",
        "compatibility_decision": "BREAKING",
        "contract_relevance": "IN_CONTRACT",
        "old_value": "0",
        "new_value": "8",
    }
    assert (
        campaign.verify_case(row, cls, (layouts, layouts), [change], "target", "both")[
            "status"
        ]
        == "verified"
    )
    change["new_value"] = "1"
    with pytest.raises(ValueError, match="directed offsets"):
        campaign.verify_case(row, cls, (layouts, layouts), [change], "target", "both")


def test_insert_client_distinguishes_unchanged_first_member() -> None:
    from formal.experiments import offset_insert_client as probe

    rows = [{"id": 0, "pos": 0}, {"id": 1, "pos": 1}]
    observed = {"old": [[0, 1], [1, 1]], "new": [[0, 0], [1, 1]]}
    assert probe.check(rows, observed) == 1
    observed["new"][1][1] = 0
    with pytest.raises(ValueError, match="new/s1"):
        probe.check(rows, observed)
    observed["new"].pop()
    with pytest.raises(ValueError, match="missing"):
        probe.check(rows, observed)


def test_clang_batches_preserve_client_statements(tmp_path: Path) -> None:
    rows = record_edit_fragment.load_export()["rows"][:7]
    record_edit_fragment._write_sources(tmp_path, rows, [])
    path = tmp_path / "consumer.c"
    original = path.read_text(encoding="utf-8").splitlines()
    record_edit_fragment._write_sources(tmp_path, rows, [], client_batch=3)
    batched = path.read_text(encoding="utf-8").splitlines()
    calls = [line for line in batched if line.startswith("batch_")]
    assert calls == ["batch_0(r);", "batch_3(r);", "batch_6(r);"]
    assert [
        line
        for line in batched
        if line != "}"
        and not line.startswith(("batch_", "static void batch_", "int main"))
    ] == [line for line in original if not line.startswith("int main")]
