# SPDX-License-Identifier: Apache-2.0
"""Release calibration controls, independent of the installed header scanners."""

from __future__ import annotations

import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from abiforge.checkers.protocol import Judgement
from abiforge.model.config import BINARY, HEADERS_STRIPPED
from abiforge.model.finding import Finding, kinds_of
from abiforge.run import calibration_transport, linux_calibration
from abiforge.run.calibration_score import metrics, score, seeded_answers
from abiforge.run.linux_calibration import pilots


def _answer(verdict: str, *rows: Finding) -> Judgement:
    return Judgement(verdict, kinds_of(rows), frozenset(), rows)


def test_declared_domain_and_observability() -> None:
    cases = pilots()
    assert set(cases) == {"mixed"} | {
        f"{name}/{kind}"
        for name in (
            "record",
            "symbol",
            "enum",
            "convention",
            "python",
            "nested",
            "callback",
            "template",
            "virtual",
        )
        for kind in ("break", "control")
    }
    for name, pair in cases.items():
        assert pair.old != pair.new
        assert any(c.required for c in pair.claims) == (
            name == "mixed" or name.endswith("/break")
        )
        assert all(c.needs <= HEADERS_STRIPPED.atoms for c in pair.claims)
        assert all(bool(c.kinds) == c.required for c in pair.claims)
        assert ("H" in pair.claim.needs) == (
            name.split("/")[0]
            in {
                "record",
                "enum",
                "convention",
                "mixed",
                "nested",
                "callback",
                "template",
                "virtual",
            }
        )


@pytest.mark.parametrize("kind", ["break", "control"])
def test_header_loss_never_earns_a_true_negative(kind: str) -> None:
    claims = pilots()["record/" + kind].claims
    quiet = _answer("NO_CHANGE")
    limited = score(claims, BINARY, quiet, "witness")
    seen = score(claims, HEADERS_STRIPPED, quiet, "witness")
    assert limited.decision == "limited"
    assert limited.assessments[0].status == "unknown"
    assert seen.decision == ("FN" if kind == "break" else "TN")
    assert metrics([limited, seen])["TN"] == int(kind == "control")
    assert metrics([limited])["limited_breaks"] == int(kind == "break")
    assert not score(claims, BINARY, _answer("BREAKING"), "witness").accepted


def test_real_removal_and_false_attribution_are_scored_separately() -> None:
    claims = pilots()["mixed"].claims
    legacy = Finding("FUNC_REMOVED", "legacy", impact="BREAKING")
    row = Finding("TYPE_SIZE_CHANGED", "Row", impact="BREAKING")
    for bad in (row, replace(row, symbol="read_b"), replace(row, symbol="get_row")):
        extra = score(claims, HEADERS_STRIPPED, _answer("BREAKING", legacy, bad), "ok")
        assert extra.decision == "TP" and not extra.accepted
        assert metrics([extra])["claims_spurious"] == 1
        allowed = replace(bad, impact="COMPATIBLE_WITH_RISK")
        assert score(
            claims, HEADERS_STRIPPED, _answer("BREAKING", legacy, allowed), "ok"
        ).accepted
    for bad in (
        replace(legacy, symbol="wrong"),
        replace(legacy, impact="COMPATIBLE"),
        replace(legacy, kind="FUNC_ADDED"),
    ):
        missed = score(claims, HEADERS_STRIPPED, _answer("BREAKING", bad), "ok")
        assert missed.decision == "TP" and not missed.accepted
        assert metrics([missed])["claims_missed"] == 1
    weaker = score(claims, BINARY, _answer("BREAKING", legacy), "ok")
    assert weaker.accepted and weaker.decision == "TP"
    assert metrics([weaker])["claims_limited"] == 3


@pytest.mark.parametrize(
    ("case", "verdict", "expected"),
    [
        ("enum/control", "REFUSED", "unknown"),
        ("record/control", "BREAKING", "FP"),
        ("convention/control", "API_BREAK", "FP"),
        ("python/break", "COMPATIBLE", "FN"),
        ("symbol/break", "API_BREAK", "FN"),
        ("symbol/break", "REFUSED", "unknown"),
    ],
)
def test_verdict_errors(case: str, verdict: str, expected: str) -> None:
    result = score(pilots()[case].claims, HEADERS_STRIPPED, _answer(verdict), "ok")
    assert not result.accepted and result.decision == expected


def test_each_seed_has_a_specific_counterexample() -> None:
    for name, fault in (
        ("enum/control", "always_breaking"),
        ("symbol/break", "always_compatible"),
        ("python/control", "always_unknown"),
        ("mixed", "all_records_public"),
        ("record/break", "ignore_pointer_records"),
        ("mixed", "wrong_entity"),
        ("mixed", "missing_means_removed"),
    ):
        evidence = BINARY if fault == "missing_means_removed" else HEADERS_STRIPPED
        claims = pilots()[name].claims
        answers = seeded_answers(claims, evidence)
        assert score(claims, evidence, answers["reference"], "ok").accepted
        assert not score(claims, evidence, answers[fault], "ok").accepted


@pytest.mark.parametrize(
    "section", [".debug_info", ".zdebug_info", ".gnu_debuglink", ".symtab"]
)
def test_refuse_debug_or_unstripped_input(section: str) -> None:
    table = f"[ 1] .dynsym DYNSYM\n[ 2] {section} PROGBITS"
    with pytest.raises(ValueError, match="stripped ELF"):
        linux_calibration.release_sections(table)


def test_probe_uses_dynamic_symbol_range_on_stripped_elf(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def output(command: list[str], **kwargs: object) -> str:
        if command[0] == "nm":
            assert "-D" in command and "-S" in command
            return "other T 1040 c0\ntransport T 1100 7\n"
        if "--disassemble=transport" in command:
            return "0000000000001040 <transport-0xc0>:\n1040: lea 0x2fc1(%rip),%rdi"
        assert command[0] == "objdump"
        assert "--start-address=0x1100" in command
        assert "--stop-address=0x1107" in command
        return "1100: endbr64\n1104: mov %ecx,%eax\n1106: ret"

    monkeypatch.setattr(subprocess, "check_output", output)
    assert calibration_transport._argument_register(tmp_path) == "ecx"


def test_frozen_extension_accepts_only_the_actual_export_replacement() -> None:
    claims = pilots()["python/break"].claims
    rename = Finding(
        "FUNC_LIKELY_RENAMED",
        "pilot_value",
        impact="BREAKING",
        old_value="pilot_value",
        new_value="pilot_current_value",
    )
    assert score(claims, BINARY, _answer("BREAKING", rename), "ok").accepted
    for wrong in (
        replace(rename, symbol="other"),
        replace(rename, old_value="other"),
        replace(rename, new_value="unrelated"),
        replace(rename, impact="COMPATIBLE"),
    ):
        assert not score(claims, BINARY, _answer("BREAKING", wrong), "ok").accepted
    # A plain removal case has no rename alternative.
    unrelated = replace(rename, symbol="legacy", old_value="legacy")
    assert not score(
        pilots()["symbol/break"].claims, BINARY, _answer("BREAKING", unrelated), "ok"
    ).accepted
