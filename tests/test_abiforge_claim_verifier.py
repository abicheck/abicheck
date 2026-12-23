# SPDX-License-Identifier: Apache-2.0
"""The claim verifier refuses every wrong statement it is built to catch.

Each control takes one correct report about measured facts and damages one
thing. The undamaged report is always checked first, so a control cannot pass
because the verifier rejects everything.
"""

from __future__ import annotations

from dataclasses import replace

import pytest
from hypothesis import given, strategies as st

from abiforge.model.claim_rules import CLAIM_RULES, OBLIGATIONS
from abiforge.model.claim_verifier import verify
from abiforge.model.claims import (
    ASSURANCE_TERMS,
    Claim,
    Evidence,
    Key,
    Profile,
    Side,
    Value,
)

X86 = Profile("x86-64", 64)
_CLOSED = frozenset({"*record.size", "field.offset", "*symbol.binding"})


def _facts(b_offset: int, size: int, *, gone: bool = False) -> dict[Key, Value]:
    out: dict[Key, Value] = {
        Key("n::R", "record.size"): size,
        Key("n::R", "record.align"): 32,
        Key("n::R", "field.offset", "a"): 0,
        Key("n::R", "field.offset", "b"): b_offset,
        Key("m::R", "record.size"): 32,
        Key("m::R", "field.offset", "b"): 0,
        Key("kept", "symbol.binding"): "global",
    }
    if not gone:
        out[Key("lost", "symbol.binding")] = "global"
    return out


def _side(side: Side, facts: dict[Key, Value], **changes: object) -> Evidence:
    return replace(Evidence(side, "dwarf", X86, facts, _CLOSED), **changes)  # type: ignore[arg-type]


OLD = _facts(32, 64)
NEW = _facts(64, 96, gone=True)
EVIDENCE = (_side("old", OLD), _side("new", NEW))
OFFSET = Claim("type_field_offset_changed", "n::R::b", "", "32", "64", "BREAKING")
SIZE = Claim("type_size_changed", "n::R", "", "64", "96", "BREAKING")
LOST = Claim("func_removed", "lost", decision="BREAKING")
REPORT = (OFFSET, SIZE, LOST)


def _status(evidence: tuple[Evidence, ...], *claims: Claim) -> list[str]:
    return [c.status for c in verify(evidence, claims).checks]


def test_a_true_report_is_checked_and_complete() -> None:
    result = verify(EVIDENCE, REPORT)
    assert result.agrees
    assert result.counts() | {"preserved": 0} == {
        "independently_checked": 3,
        "contradicted": 0,
        "insufficient_evidence": 0,
        "unsupported": 0,
        "conflicting_evidence": 0,
        "omitted": 0,
        "preserved": 0,
        "differences": 3,
        "conflicts": 0,
    }
    # Preservation is stated only for what was measured equal on both sides.
    assert Key("n::R", "record.align") in result.preserved
    assert Key("lost", "symbol.binding") not in result.preserved


@pytest.mark.parametrize(
    ("damage", "claim"),
    [
        ("old and new reversed", replace(OFFSET, old="64", new="32")),
        ("bytes for bits", replace(OFFSET, old="4", new="8")),
        ("the wrong record", replace(OFFSET, entity="m::R::b")),
        ("a member that stayed", replace(OFFSET, entity="n::R::a")),
        ("a break called compatible", replace(OFFSET, decision="COMPATIBLE")),
        ("a symbol that stayed", replace(LOST, entity="kept")),
        ("a removal called an addition", replace(LOST, kind="func_added")),
        ("an entity on neither side", replace(SIZE, entity="n::Ghost")),
        ("a made-up size", replace(SIZE, new="128")),
    ],
)
def test_a_false_statement_is_contradicted(damage: str, claim: Claim) -> None:
    result = verify(EVIDENCE, (claim,))
    assert [c.status for c in result.checks] == ["contradicted"], damage
    assert not result.agrees


@pytest.mark.parametrize("dropped", REPORT)
def test_a_measured_change_left_out_is_an_omission(dropped: Claim) -> None:
    result = verify(EVIDENCE, [c for c in REPORT if c != dropped])
    assert len(result.omissions) == 1
    assert dropped.kind in result.omissions[0].accepted_kinds
    assert not result.agrees


def test_a_repeated_finding_is_refused_once() -> None:
    assert _status(EVIDENCE, OFFSET, OFFSET) == [
        "independently_checked",
        "contradicted",
    ]


def test_a_homonym_is_never_guessed() -> None:
    result = verify(EVIDENCE, (replace(SIZE, entity="R"),))
    assert result.checks[0].status == "insufficient_evidence"
    assert result.checks[0].reason == "ambiguous entity"


def test_a_kind_without_a_rule_is_unsupported_not_verified() -> None:
    check = verify(EVIDENCE, (Claim("soname_changed", "n::R"),)).checks[0]
    assert (check.status, check.assurance) == ("unsupported", "unknown")


@pytest.mark.parametrize("aspect", ["machine", "pointer_bits"])
def test_evidence_about_another_target_confirms_nothing(aspect: str) -> None:
    other = replace(X86, **{aspect: "aarch64" if aspect == "machine" else 32})
    foreign = (EVIDENCE[0], _side("new", NEW, profile=other))
    result = verify(foreign, REPORT)
    assert {c.status for c in result.checks} == {"insufficient_evidence"}
    assert not result.preserved and not result.agrees
    # Two targets within one side are a contradiction of the evidence itself.
    mixed = (*EVIDENCE, _side("new", NEW, source="probe", profile=other))
    assert set(_status(mixed, *REPORT)) == {"conflicting_evidence"}


def test_disagreeing_sources_confirm_neither_value() -> None:
    probe = _side("new", {Key("n::R", "record.size"): 128}, source="probe")
    result = verify((*EVIDENCE, probe), REPORT)
    assert result.checks[1].status == "conflicting_evidence"
    assert result.conflicts == (Key("n::R", "record.size"),)
    assert not result.agrees


def test_an_open_inventory_never_proves_a_removal() -> None:
    partial = (EVIDENCE[0], _side("new", NEW, closed=frozenset()))
    assert _status(partial, LOST) == ["insufficient_evidence"]
    assert "lost" not in {o.key.entity for o in verify(partial, ()).omissions}


def test_nothing_measured_is_not_agreement() -> None:
    assert not verify((), ()).agrees
    assert not verify((_side("old", {}), _side("new", {})), ()).agrees


def test_a_source_that_states_a_fact_twice_is_refused() -> None:
    row = (Key("R", "record.size"), 8)
    with pytest.raises(ValueError, match="duplicate observation"):
        Evidence.collect([row, row])
    with pytest.raises(ValueError, match="source given twice"):
        verify((*EVIDENCE, EVIDENCE[0]), ())


def test_the_sidecar_states_what_stays_unverified() -> None:
    row = verify(EVIDENCE, REPORT).to_dict()["claims"][0]
    assert row["rule"] == "field.offset/changed"
    assert row["measured"] == {"old": 32, "new": 64}
    assert row["assurance"]["term"] == "verified"
    assert row["assurance"]["evidence"] == ["dwarf"]
    assert "consumer_reads_member" in row["assurance"]["unverified"]
    assert "headers_match_binaries" in row["assurance"]["assumptions"]
    assert set(ASSURANCE_TERMS.values()) == {"verified", "conflict", "unknown"}


@given(
    old=st.integers(1, 40),
    new=st.integers(1, 40),
    said=st.tuples(st.integers(1, 40), st.integers(1, 40)),
)
def test_only_the_measured_values_are_confirmed(
    old: int, new: int, said: tuple[int, int]
) -> None:
    sides = (_side("old", _facts(32, old)), _side("new", _facts(32, new)))
    claim = replace(SIZE, old=str(said[0]), new=str(said[1]))
    confirmed = _status(sides, claim) == ["independently_checked"]
    assert confirmed is (said == (old, new) and old != new)


@given(kept=st.sets(st.sampled_from(sorted(OLD, key=str))))
def test_removing_evidence_never_confirms_more(kept: set[Key]) -> None:
    """Weaker evidence may leave a claim open. It cannot turn one true or false."""
    weak = (
        _side("old", {k: v for k, v in OLD.items() if k in kept}, closed=frozenset()),
        _side("new", {k: v for k, v in NEW.items() if k in kept}, closed=frozenset()),
    )
    assert set(_status(weak, *REPORT)) <= {
        "independently_checked",
        "insufficient_evidence",
    }


def test_every_rule_names_a_real_kind_and_a_decision() -> None:
    from abiforge.checkers.kind_catalog import kind_names

    named = set(CLAIM_RULES) | {k for o in OBLIGATIONS for k in o.kinds}
    assert {n.upper() for n in named} <= set(kind_names())
    assert all(rule.decisions for rule in CLAIM_RULES.values())
    assert len(CLAIM_RULES) == 54
