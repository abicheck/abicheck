# SPDX-License-Identifier: Apache-2.0
"""A fault put into one phase is reported at that phase, not at a later one.

The input is a real comparison: compiled libraries, measured facts and what
every phase of abicheck said about them. Each control then changes one thing.
"""

from __future__ import annotations

import shutil
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from abiforge.checkers.claim_phases import Phases, run_phases
from abiforge.checkers.claim_reports import from_sarif
from abiforge.model.claim_fixtures import pairs
from abiforge.model.claims import Claim, Key
from abiforge.run import phase_campaign
from abiforge.run.claim_campaign import build, run as run_claims
from abiforge.run.claim_observers import Observed, observe
from abiforge.run.phase_campaign import (
    CLI_PAIRS,
    PHASES,
    command_divergence,
    first_divergence,
    run as run_phase_pairs,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        sys.platform != "linux"
        or not all(shutil.which(t) for t in ("gcc", "g++", "readelf", "castxml")),
        reason="requires Linux, GCC, binutils and CastXML",
    ),
]
_PAIRS = {p.name: p for p in pairs()}


@pytest.fixture(scope="module")
def measured(
    tmp_path_factory: pytest.TempPathFactory,
) -> tuple[Observed, Observed, Phases]:
    """``record_insert``: a member put before another moves its offset."""
    work = tmp_path_factory.mktemp("phases")
    pair = _PAIRS["record_insert"]
    old = build(pair, pair.old, work / "old", "gcc")
    new = build(pair, pair.new, work / "new", "gcc")
    phases = run_phases((old.library, [old.header]), (new.library, [new.header]), work)
    return observe(old, "old", work / "o"), observe(new, "new", work / "n"), phases


def _offset(phases: Phases) -> tuple[Key, Claim]:
    claim = next(c for c in phases.classified if c.kind == "type_field_offset_changed")
    key = next(
        k
        for k in phases.extracted[1]
        if k.aspect == "field.offset"
        and phases.extracted[0].get(k, phases.extracted[1][k]) != phases.extracted[1][k]
    )
    return key, claim


def _without(claims: tuple[Claim, ...], kind: str) -> tuple[Claim, ...]:
    """Drop the fact's finding, however the detectors named it."""
    return tuple(c for c in claims if kind not in c.kind)


def _swap(claims: tuple[Claim, ...], old: Claim, new: Claim) -> tuple[Claim, ...]:
    return tuple(new if c == old else c for c in claims)


def _extraction(p: Phases) -> Phases:
    key, _ = _offset(p)
    lost = {k: v for k, v in p.extracted[1].items() if k != key}
    return replace(p, extracted=(p.extracted[0], lost))


def _units(p: Phases) -> Phases:
    key, _ = _offset(p)
    bits = p.extracted[1][key]
    assert isinstance(bits, int)
    scaled = {**p.extracted[1], key: bits // 8}
    return replace(p, extracted=(p.extracted[0], scaled))


def _serialization(p: Phases) -> Phases:
    key, _ = _offset(p)
    return replace(p, restored=(p.restored[0], {**p.restored[1], key: 0}))


def _reversed(p: Phases) -> Phases:
    _, claim = _offset(p)
    wrong = replace(claim, old=claim.new, new=claim.old)
    return replace(p, detected=(*p.detected, replace(wrong, decision=None)))


def _policy(p: Phases) -> Phases:
    _, claim = _offset(p)
    safe = replace(claim, decision="COMPATIBLE")
    return replace(p, classified=_swap(p.classified, claim, safe))


def _unrecorded(p: Phases) -> Phases:
    _, claim = _offset(p)
    ledger = p.recorded.copy()
    del ledger[claim.kind, claim.entity]
    return replace(p, recorded=ledger)


def _duplicate(p: Phases) -> Phases:
    _, claim = _offset(p)
    return replace(p, classified=(*p.classified, claim))


def _aspect_lost(aspect: str) -> Callable[[Phases], Phases]:
    """A fact left out everywhere, so no key is there to miss."""
    return lambda p: replace(
        p,
        extracted=tuple(  # type: ignore[arg-type]
            {k: v for k, v in side.items() if k.aspect != aspect}
            for side in p.extracted
        ),
    )


@pytest.mark.parametrize(
    ("phase", "damage"),
    [
        ("extraction", _extraction),
        ("extraction", _units),
        ("extraction", _aspect_lost("record.align")),
        ("extraction", _aspect_lost("function.param_depth")),
        ("serialization", _serialization),
        ("detection", lambda p: replace(p, detected=_without(p.detected, "offset"))),
        ("detection", _reversed),
        ("policy", lambda p: replace(p, classified=_without(p.classified, "offset"))),
        ("policy", _policy),
        ("policy", _unrecorded),
        ("policy", _duplicate),
        ("gate", lambda p: replace(p, exit_code=0)),
        ("gate", lambda p: replace(p, verdict="COMPATIBLE")),
        ("json", lambda p: replace(p, json=p.json[1:])),
        ("json", lambda p: replace(p, json=(*p.json, p.json[0]))),
        ("sarif", lambda p: replace(p, sarif=p.sarif[1:])),
    ],
)
def test_a_fault_is_reported_at_its_own_phase(
    measured: tuple[Observed, Observed, Phases],
    phase: str,
    damage: Callable[[Phases], Phases],
) -> None:
    old, new, phases = measured
    assert first_divergence(old, new, phases) is None
    found = first_divergence(old, new, damage(phases))
    assert found is not None and found.phase == phase, found


@pytest.mark.parametrize(
    ("cli", "faulty", "phases"),
    [(True, False, 9), (False, False, 8), (True, True, 8)],
)
def test_a_command_that_did_not_run_is_not_counted(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    cli: bool,
    faulty: bool,
    phases: int,
) -> None:
    ran: list[str] = []
    measured = Phases(({}, {}), ({}, {}), (), (), Counter(), "NO_CHANGE", 0, (), ())
    fault = phase_campaign.Divergence("gate", "x") if faulty else None

    def command(*_: object) -> tuple[object, ...]:
        ran.append("cli")
        return 0, "NO_CHANGE", (), ()

    for name, fake in {
        "build": lambda pair, side, out, toolchain: SimpleNamespace(
            library=out, header=out
        ),
        "observe": lambda *_: None,
        "run_phases": lambda *_: measured,
        "first_divergence": lambda *_: fault,
        "run_cli": command,
    }.items():
        monkeypatch.setattr(phase_campaign, name, fake)
    outcome = phase_campaign._run_pair((next(iter(pairs())), "gcc", tmp_path, cli))
    assert (outcome.phases, outcome.divergence) == (phases, fault)
    assert len(ran) == phases - 8


@pytest.mark.parametrize("findings", [True, False])
def test_the_command_is_held_to_the_typed_run(
    measured: tuple[Observed, Observed, Phases], findings: bool
) -> None:
    phases = measured[2]
    if not findings:
        phases = replace(phases, json=(), sarif=(), verdict="NO_CHANGE", exit_code=0)
    same = (phases.exit_code, phases.verdict, phases.json, phases.sarif)
    assert command_divergence(phases, *same) is None
    for i, wrong in (
        (0, 1),
        (1, "COMPATIBLE"),
        (2, (*phases.json, Claim("func_removed", "f"))),
        (3, (*phases.sarif, Claim("func_removed", "f"))),
    ):
        said = (*same[:i], wrong, *same[i + 1 :])
        found = command_divergence(phases, *said)  # type: ignore[arg-type]
        assert found is not None and found.phase == "cli"


def test_missing_measurements_stop_at_the_first_phase(
    measured: tuple[Observed, Observed, Phases],
) -> None:
    old, new, phases = measured
    found = first_divergence(replace(old, evidence=()), new, phases)
    assert found is not None and found.phase == "observation"
    for sides in ((replace(old, gaps=("x",)), new), (old, replace(new, gaps=("x",)))):
        found = first_divergence(*sides, phases)
        assert found is not None and found.phase == "observation"
        assert found.detail == "not measured: x"


@pytest.mark.parametrize("verdict", ["UNCONFIRMED", "COMPATIBLE", "API_BREAK"])
def test_an_unchanged_pair_with_another_verdict_fails_the_gate(
    tmp_path: Path, verdict: str
) -> None:
    """Exit 0 does not settle the verdict."""
    pair = _PAIRS["record_insert"]
    built = [build(pair, pair.old, tmp_path / n, "gcc") for n in ("old", "new")]
    phases = run_phases(*((b.library, [b.header]) for b in built), tmp_path)
    old, new = (
        observe(b, side, tmp_path / f"o-{side}")
        for b, side in zip(built, ("old", "new"), strict=True)
    )
    assert (phases.exit_code, phases.verdict) == (0, "NO_CHANGE")
    assert first_divergence(old, new, phases) is None
    found = first_divergence(old, new, replace(phases, verdict=verdict))
    assert found is not None and found.phase == "gate"


def test_a_finding_without_a_symbol_is_malformed() -> None:
    def log(rule: str) -> dict:
        return {"runs": [{"results": [{"ruleId": rule, "properties": {}}]}]}

    assert from_sarif(log("evidence_coverage")) == ()
    with pytest.raises(ValueError, match="without a symbol"):
        from_sarif(log("type_size_changed"))


def test_one_pair_per_family_holds_through_the_command(tmp_path: Path) -> None:
    chosen = [p for p in pairs() if p.name in CLI_PAIRS]
    assert len(chosen) == len(CLI_PAIRS) == 6
    done = run_phase_pairs(tmp_path, ["gcc"], chosen, jobs=2, cli=CLI_PAIRS)
    assert [(o.pair, o.divergence) for o in done if o.divergence] == []
    assert {o.phases for o in done} == {len(PHASES)}


def test_no_lane_calls_a_measured_change_safe(tmp_path: Path) -> None:
    """Weak evidence may leave a change out only with an unconfirmed verdict."""
    chosen = [_PAIRS[n] for n in ("record_insert", "param_drop", "base_virtual_same")]
    lanes = ("full", "headers", "binary")
    done = run_claims(tmp_path, ["gcc"], chosen, jobs=2, lanes=lanes)
    assert len(done) == 9
    assert [(o.pair, o.lane, o.problem) for o in done if not o.ok] == []
    shown = [o.to_dict()["verification"]["claims"] for o in done]
    assert any(c["assurance"]["status"] == "independently_checked" for c in shown[0])
    bare = {o.pair: o for o in done if o.lane == "binary"}
    assert bare["record_insert"].verdict == "UNCONFIRMED"
    assert bare["record_insert"].verification.omissions
