# SPDX-License-Identifier: Apache-2.0
"""The generator's model, and controls that its judgement can fail."""

from __future__ import annotations

import json
import random
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.errors import SnapshotError
from abiforge.model.generated_library import (
    NEUTRAL,
    OPERATIONS,
    Inapplicable,
    apply,
    generate_library,
    propose_edit,
    render,
    restoring_edit,
)
from abiforge.run import claim_campaign, generated_edits, promote_failure

needs_tools = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (
            sys.platform == "linux"
            and all(map(shutil.which, ("gcc", "castxml", "readelf")))
        ),
        reason="needs Linux, gcc, castxml and readelf",
    ),
]


def _struct(number: int, name: str, *members: str) -> dict:
    parts = [[f"m{number}{i}", text] for i, text in enumerate(members)]
    return {"id": f"d{number}", "kind": "struct", "name": name, "parts": parts}


def _case(edits: list[dict], scenario: str = "multiple") -> dict:
    decls = [
        _struct(0, "S0", "int m00", "int m01"),
        _struct(1, "S1", "int m10", "int m11"),
        {"id": "d2", "kind": "function", "name": "f0", "type": "int",
         "parts": [["m20", "int m20"]]},
    ]  # fmt: skip
    return {
        "schema": generated_edits.SCHEMA,
        "campaign": generated_edits.CAMPAIGN,
        "seed": 0,
        "index": 0,
        "scenario": scenario,
        "library": {"lang": "c", "flags": ["-O2"], "decls": decls},
        "edits": edits,
        "refused": 0,
    }


SWAP = {"op": "swap", "target": "d0", "parts": ["m00", "m01"]}
SWAP_OTHER = {"op": "swap", "target": "d1", "parts": ["m10", "m11"]}
REORDER = {"op": "reorder", "order": ["d2", "d1", "d0"]}


@pytest.mark.parametrize("lang", ["c", "c++"])
def test_a_seed_names_one_library_and_edits_do_not_touch_their_input(lang):
    applied = set()
    for seed in range(120):
        library = generate_library(random.Random(seed), lang, 9)
        assert library == generate_library(random.Random(seed), lang, 9)
        before = json.dumps(library)
        rng = random.Random(seed)
        for number, op in enumerate(OPERATIONS):
            try:
                edit = propose_edit(rng, library, op, number)
                result = apply(library, edit)
                restored = apply(result, restoring_edit(library, edit))
            except Inapplicable:
                continue
            applied.add(op)
            assert json.dumps(library) == before
            assert json.loads(json.dumps(edit)) == edit
            assert restored == library, op
    assert applied >= set(OPERATIONS) - ({"version"} if lang == "c++" else {"base"})


def test_every_line_belongs_to_the_declaration_that_is_dropped_for_it():
    library = generate_library(random.Random(3), "c++", 9)
    out = render(library)
    for ident, line in zip(out.header_ids, out.side.header.splitlines(), strict=True):
        decl = next(d for d in library["decls"] if d["id"] == ident)
        assert decl["name"] in line


def test_a_reorder_never_moves_a_name_between_two_scopes():
    """``S0`` in ``n0`` names another record before and after ``n0::S0``."""
    outer = _struct(0, "S0", "int m00")
    user = {**_struct(1, "S1", "S0 m10"), "scope": "n0"}
    inner = {**_struct(2, "S0", "double m20"), "scope": "n0"}
    library = {"lang": "c++", "flags": [], "decls": [outer, user, inner]}
    for seed in range(20):
        with pytest.raises(Inapplicable):
            propose_edit(random.Random(seed), library, "reorder", 1)
    library["decls"][2]["name"] = "S2"
    assert propose_edit(random.Random(0), library, "reorder", 1)["order"]


def _reports(monkeypatch, change) -> None:
    """Let *change* falsify each report before anything judges it."""
    honest = claim_campaign.to_report
    monkeypatch.setattr(
        claim_campaign, "to_report", lambda result: change(honest(result))
    )


def _without_s0(report: dict) -> dict:
    kept = [c for c in report["changes"] if c["symbol"] != "S0"]
    return {**report, "changes": kept}


def _judge(case: dict, root: Path) -> generated_edits.Judged:
    return generated_edits.judge_case(case, root, "gcc")


class TestCampaign:
    pytestmark = needs_tools

    @pytest.mark.parametrize(
        "scenario,edits",
        [
            ("multiple", [SWAP, SWAP_OTHER]),
            ("twin", [SWAP, REORDER]),
            ("control", [REORDER]),
            ("unknown", [SWAP]),
        ],
    )
    def test_an_honest_report_agrees(self, tmp_path, scenario, edits):
        judged = _judge(_case(edits, scenario), tmp_path)
        assert (judged.status, judged.detail) == ("agree", "")
        assert bool(judged.measured) is (edits != [REORDER])

    @pytest.mark.parametrize(
        "change,rule,owner",
        [
            (_without_s0, "field.offset/changed", "S0"),
            (
                lambda r: {**r, "changes": [
                    {**c, "symbol": "S1" if c["symbol"] == "S0" else c["symbol"]}
                    for c in r["changes"]]},
                "type_field_offset_changed", "S1",
            ),
            (
                lambda r: {**r, "changes": [
                    {**c, "old_value": c["new_value"], "new_value": c["old_value"]}
                    for c in r["changes"]]},
                "type_field_offset_changed", "S0",
            ),
        ],
        ids=["dropped", "wrong record", "sides exchanged"],
    )  # fmt: skip
    def test_a_false_report_is_a_discrepancy(
        self, tmp_path, monkeypatch, change, rule, owner
    ):
        _reports(monkeypatch, change)
        judged = _judge(_case([SWAP]), tmp_path)
        assert judged.status == "discrepancy"
        assert (judged.failure.rule, judged.failure.owner) == (rule, owner)

    def test_a_break_reported_for_a_neutral_edit_is_a_discrepancy(
        self, tmp_path, monkeypatch
    ):
        _reports(monkeypatch, lambda r: {**r, "verdict": "BREAKING"})
        judged = _judge(_case([REORDER], "control"), tmp_path)
        assert (judged.status, judged.failure.rule) == ("discrepancy", "verdict")

    @pytest.mark.parametrize("verdict", ["NO_CHANGE", "COMPATIBLE", "API_BREAK"])
    def test_a_verdict_milder_than_its_findings_is_a_discrepancy(
        self, tmp_path, monkeypatch, verdict
    ):
        _reports(monkeypatch, lambda r: {**r, "verdict": verdict})
        judged = _judge(_case([SWAP]), tmp_path)
        assert (judged.status, judged.failure.rule) == ("discrepancy", "verdict")
        assert judged.failure.owner == "S0"

    @pytest.mark.parametrize("step", ["observe", "_report"])
    def test_a_tool_that_fails_after_the_build_is_no_rejection(
        self, tmp_path, monkeypatch, step
    ):
        def broken(*_args):
            raise subprocess.CalledProcessError(1, "readelf")

        monkeypatch.setattr(claim_campaign, step, broken)
        with pytest.raises(subprocess.CalledProcessError):
            _judge(_case([SWAP]), tmp_path)

    def test_a_missing_client_answer_is_no_agreement(self, tmp_path, monkeypatch):
        monkeypatch.setattr(generated_edits, "_client", lambda *_: None)
        judged = _judge(_case([SWAP]), tmp_path / "honest")
        assert (judged.status, judged.detail) == (
            "unsupported",
            generated_edits._NO_CLIENT,
        )
        # What the other observers refute stays refuted.
        _reports(monkeypatch, _without_s0)
        assert _judge(_case([SWAP]), tmp_path / "false").status == "discrepancy"

    def test_an_invalid_program_is_no_finding(self, tmp_path):
        bad = {"op": "retype", "target": "d0", "part": "m00", "text": "nothing m00"}
        judged = _judge(_case([bad]), tmp_path)
        assert (judged.status, judged.failure) == ("rejected", None)

    def test_the_compiler_drops_only_what_it_refuses(self):
        library = _case([])["library"]
        library["decls"].insert(1, _struct(7, "S7", "missing m70"))
        compiler = generated_edits.Compiler(("gcc",), generated_edits.Budget())
        kept = compiler.prune(library)
        assert [d["id"] for d in kept["decls"]] == ["d0", "d1", "d2"]
        assert compiler.refused == 1
        spent = generated_edits.Budget(compiles=1)
        with pytest.raises(generated_edits.Rejected, match="budget"):
            generated_edits.Compiler(("gcc",), spent).prune(library)

    def test_a_failure_reduces_replays_and_is_promoted_only_while_it_exists(
        self, tmp_path, monkeypatch, capsys
    ):
        case = _case([SWAP_OTHER, SWAP])
        with monkeypatch.context() as patch:
            _reports(patch, _without_s0)
            first = _judge(case, tmp_path / "first")
            smallest, reduction = generated_edits.reduce_case(
                case, "gcc", tmp_path / "reduce", 40
            )
            data = generated_edits.artifact(case, "gcc", first, smallest, reduction)
            path = tmp_path / "artifact.json"
            path.write_text(json.dumps(data))
            assert reduction.single_deletion_minimal
            assert [d["name"] for d in smallest["library"]["decls"]] == ["S0"]
            assert smallest["edits"] == [SWAP]
            assert smallest["library"]["flags"] == []
            replayed = generated_edits.replay_artifact(path, tmp_path / "again")
            assert replayed.failure == first.failure
            args = [str(path), "--bug-class", "x", "--cases", str(tmp_path / "cases")]
            assert promote_failure.main([*args, "--name", "confirmed"]) == 0
        promoted = json.loads((tmp_path / "cases/confirmed.json").read_text())
        assert promoted["measured"] == ["S0 field.offset m00", "S0 field.offset m01"]
        # The defect is gone now, so the same artifact proves nothing.
        assert promote_failure.main([*args, "--name", "stale"]) == 1
        assert "not promoted" in capsys.readouterr().err
        assert not (tmp_path / "cases/stale.json").exists()

    def test_a_crash_while_reducing_is_not_the_failure_sought(
        self, tmp_path, monkeypatch
    ):
        """CastXML crashed on one smaller candidate and ended the whole run."""
        case = _case([SWAP_OTHER, SWAP])
        judge = generated_edits.judge_case

        def fragile(candidate, *args, **kwargs):
            if len(candidate["edits"]) == 1:
                raise SnapshotError("castxml failed (exit 245)")
            return judge(candidate, *args, **kwargs)

        with monkeypatch.context() as patch:
            _reports(patch, _without_s0)
            patch.setattr(generated_edits, "judge_case", fragile)
            smallest, reduction = generated_edits.reduce_case(
                case, "gcc", tmp_path / "reduce", 40
            )
        assert smallest["edits"] == case["edits"]
        assert reduction.trials > 0

    def test_a_small_run_accounts_for_every_case(self, tmp_path):
        budget = generated_edits.Budget(cases=4, seconds=300, jobs=2)
        receipt = generated_edits.run(tmp_path / "out", 0, ("gcc",), budget)
        rows = json.loads((tmp_path / "out/rows.json").read_text())
        assert sum(receipt["statuses"].values()) == len(rows) == 4
        assert receipt["statuses"]["discrepancy"] == 0, receipt["discrepancies"]
        assert receipt["statuses"]["agree"] >= 1


def test_neutral_edits_are_a_part_of_all_edits():
    assert set(OPERATIONS) > NEUTRAL
