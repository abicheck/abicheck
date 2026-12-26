# SPDX-License-Identifier: Apache-2.0
"""The claim verifier refuses every wrong statement it is built to catch.

Each control takes one correct report about measured facts and damages one
thing. The undamaged report is always checked first, so a control cannot pass
because the verifier rejects everything.
"""

from __future__ import annotations

import itertools
from dataclasses import replace

import pytest
from hypothesis import given, strategies as st

from abicheck.policy.release_outcome import (
    RELEASE_OPERATIONAL_SENTINELS,
    RELEASE_VERDICT_ORDER,
)
from abiforge.model.claim_rules import CLAIM_RULES, OBLIGATIONS
from abiforge.model.claim_verifier import verify
from abiforge.model.claims import (
    ASSURANCE_TERMS,
    VERDICTS,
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


def _both(
    old: dict[Key, Value], new: dict[Key, Value], *closed: str
) -> tuple[Evidence, Evidence]:
    shut = frozenset(closed)
    return _side("old", old, closed=shut), _side("new", new, closed=shut)


@pytest.mark.parametrize(
    ("kind", "aspect", "old", "new", "said"),
    [
        ("func_variadic_added", "function.variadic", False, True, "BREAKING"),
        ("func_variadic_removed", "function.variadic", True, False, "BREAKING"),
        ("symbol_binding_changed", "symbol.binding", "global", "weak", "COMPATIBLE"),
        (
            "symbol_binding_strengthened",
            "symbol.binding",
            "weak",
            "global",
            "COMPATIBLE",
        ),
    ],
)
def test_a_kind_that_names_a_direction_is_held_to_it(
    kind: str, aspect: str, old: Value, new: Value, said: str
) -> None:
    render = CLAIM_RULES[kind].render
    assert render is not None
    for before, after, status in (
        (old, new, "independently_checked"),
        (new, old, "contradicted"),
    ):
        key = Key("f", aspect)
        claim = Claim(kind, "f", "", render(before), render(after), said)
        assert _status(_both({key: before}, {key: after}), claim) == [status]


@pytest.mark.parametrize(
    ("owner", "witness", "member", "kind"),
    [
        ("R", "record.size", "field.offset", "type_field_removed"),
        ("E", "enum.size", "enum.value", "enum_member_removed"),
    ],
)
def test_losing_the_last_member_is_seen(
    owner: str, witness: str, member: str, kind: str
) -> None:
    """Without members only another fact shows that the entity was read."""
    here = {Key(owner, witness): 32}
    full = here | {Key(owner, member, "only"): 0}
    claim = Claim(kind, f"{owner}::only", "", "0" if member[0] == "e" else None)
    claim = replace(claim, decision="BREAKING")
    sides = _both(full, here, member)
    assert _status(sides, claim) == ["independently_checked"]
    assert [o.key.slot for o in verify(sides, ()).omissions] == ["only"]
    # A source that does not have the entity listed nothing about it.
    unread = _both(full, {Key("other", witness): 32}, member)
    assert _status(unread, claim) == ["insufficient_evidence"]
    assert verify(unread, ()).omissions == ()
    # Nor does another source that has it but lists no members.
    probe = _side("new", here, source="probe", closed=frozenset())
    assert _status((*unread, probe), claim) == ["insufficient_evidence"]


def test_a_replaced_overload_is_shown_with_its_own_measurement() -> None:
    old = {Key("_Z1fi", "function.name"): "f", Key("_Z1fi", "function.params"): ("i",)}
    new = {Key("_Z1fl", "function.name"): "f", Key("_Z1fl", "function.params"): ("l",)}
    claim = Claim("func_params_changed", "_Z1fi", decision="BREAKING")
    row = verify(_both(old, new, "*function.name"), (claim,)).to_dict()["claims"][0]
    assert row["assurance"]["status"] == "independently_checked"
    assert row["measured"] == {"old": ("i",), "new": ("l",)}
    # Two candidates settle nothing.
    twice = new | {Key("_Z1fs", "function.name"): "f"}
    assert _status(_both(old, twice, "*function.name"), claim) == [
        "insufficient_evidence"
    ]


def _table(*slots: str, name: str = "C") -> dict[Key, Value]:
    return {
        Key("_ZN1C1fEv", "function.name"): "C::f",
        Key(name, "record.vtable"): slots,
    }


@pytest.mark.parametrize(
    ("new", "decision", "status"),
    [
        (_table("C::g", "C::f"), "BREAKING", "independently_checked"),
        (_table("C::g", "C::f"), "COMPATIBLE", "contradicted"),
        (_table("C::g", "C::f"), None, "insufficient_evidence"),
        (_table("C::f", "C::g"), "BREAKING", "contradicted"),
        # The table was not measured on this side, so nothing was compared.
        (_table("C::f", name="Other"), "BREAKING", "insufficient_evidence"),
    ],
)
def test_a_method_moved_in_a_vtable(
    new: dict[Key, Value], decision: str | None, status: str
) -> None:
    claim = Claim("type_vtable_changed", "_ZN1C1fEv", decision=decision)
    assert _status(_both(_table("C::f", "C::g"), new), claim) == [status]


def test_a_changed_sentinel_is_the_change_of_its_enumerator() -> None:
    at = Key("n::Color", "enum.value", "MAX")
    sides = _both({at: 3}, {at: 4}, "enum.value")
    claim = Claim("enum_last_member_value_changed", "n::Color::MAX", "", "3", "4")
    assert verify(sides, (claim,)).omissions == ()
    other = replace(claim, entity="n::Color::MIN")
    assert [o.key for o in verify(sides, (other,)).omissions] == [at]


@pytest.mark.parametrize(
    ("old", "new", "ways", "status"),
    [
        ("signed:32", "unsigned:32", (), "independently_checked"),
        ("*record:A", "*record:B", (), "independently_checked"),
        ("void", "signed:32", (), "independently_checked"),
        ("signed:32", "float:64", (), "contradicted"),
        ("signed:32", "float:32", (), "contradicted"),
        ("signed:32", "signed:64", (), "contradicted"),
        ("signed:32", "void", (), "contradicted"),
        ("signed:32", "record:A", (None, "memory"), "contradicted"),
        ("void", "record:A", (None, "memory"), "contradicted"),
        ("record:A", "record:B", ("registers:SSE", "memory"), "contradicted"),
        ("record:A", "record:B", ("memory", "memory"), "insufficient_evidence"),
        ("record:A", "record:B", (), "insufficient_evidence"),
        ("signed:32", "enum:E", (), "insufficient_evidence"),
    ],
)
def test_a_source_only_return_change_needs_the_return_convention(
    old: str, new: str, ways: tuple[str | None, ...], status: str
) -> None:
    facts = [{Key("f", "function.return"): text} for text in (old, new)]
    for side, way in zip(facts, ways, strict=False):
        if way is not None:
            side[Key("f", "function.return_abi")] = way
    claim = Claim("func_return_changed", "f", decision="API_BREAK")
    sides = _both(facts[0], facts[1])
    assert _status(sides, claim) == [status]
    # A break is what the changed type says by itself.
    assert _status(sides, replace(claim, decision="BREAKING")) == [
        "independently_checked"
    ]


@pytest.mark.parametrize(
    ("packed", "align", "status"),
    [
        ((False, True), (32, 8), "independently_checked"),
        ((True, True), (16, 8), "independently_checked"),
        ((True, True), (8, 8), "contradicted"),
        ((False, False), (32, 128), "contradicted"),
        ((None, None), (32, 128), "insufficient_evidence"),
    ],
)
def test_alignment_alone_is_no_packing_change(
    packed: tuple[bool | None, ...], align: tuple[int, ...], status: str
) -> None:
    facts: list[dict[Key, Value]] = []
    for is_packed, bits in zip(packed, align, strict=True):
        facts.append({Key("R", "record.align"): bits})
        if is_packed is not None:
            facts[-1][Key("R", "record.packed")] = is_packed
    claim = Claim("struct_packing_changed", "R", decision="BREAKING")
    sides = _both(facts[0], facts[1])
    assert _status(sides, claim) == [status]
    # The answer names the rule whose values it shows.
    (check,) = verify(sides, [claim]).checks
    aspect = check.rule.partition("/")[0]
    assert aspect == ("record.align" if packed == (True, True) else "record.packed")
    assert (check.old, check.new) == tuple(f.get(Key("R", aspect)) for f in facts)


def test_a_lost_size_finding_is_an_omission() -> None:
    at = Key("table", "symbol.size")
    sides = _both({at: 64}, {at: 128})
    claim = Claim("symbol_size_changed", "table", "", "8", "16", "BREAKING")
    assert verify(sides, (claim,)).agrees
    assert [o.key for o in verify(sides, ()).omissions] == [at]


def test_every_fact_a_check_reads_must_be_undisputed() -> None:
    old = {Key("_Z1fi", "function.name"): "f", Key("_Z1fi", "function.params"): ("i",)}
    new = {Key("_Z1fl", "function.name"): "f", Key("_Z1fl", "function.params"): ("l",)}
    sides = _both(old, new, "*function.name")
    claim = Claim("func_params_changed", "_Z1fi", decision="BREAKING")
    assert _status(sides, claim) == ["independently_checked"]
    for key, other in (
        (Key("_Z1fl", "function.params"), ("s",)),
        (Key("_Z1fl", "function.name"), "g"),
    ):
        rival = _side("new", {key: other}, source="probe")
        assert _status((*sides, rival), claim) == ["conflicting_evidence"]

    moved = Claim("type_vtable_changed", "_ZN1C1fEv", decision="BREAKING")
    before, after = _table("C::f", "C::g"), _table("C::g", "C::f")
    sides = _both(before, after)
    named = Key("_ZN1C1fEv", "function.name")
    rival = _side("old", {named: "C::g"}, source="probe")
    assert _status((*sides, rival), moved) == ["conflicting_evidence"]
    table = Key("C", "record.vtable")
    rival = _side("new", {table: ("C::f", "C::g")}, source="probe")
    assert _status((*sides, rival), moved) == ["insufficient_evidence"]


@pytest.mark.parametrize(
    ("slots", "status"),
    [
        ((2, 2), "contradicted"),
        ((1, 2), "independently_checked"),
        ((None, None), "insufficient_evidence"),
        ((None, 2), "insufficient_evidence"),
    ],
)
def test_an_overload_is_placed_by_its_own_slot(
    slots: tuple[int | None, ...], status: str
) -> None:
    """``f(int), g, f(double)`` became ``g, f(int), f(double)``."""
    facts = [_table("C::f", "C::g", "C::f"), _table("C::g", "C::f", "C::f")]
    for side, slot in zip(facts, slots, strict=True):
        if slot is not None:
            side[Key("_ZN1C1fEv", "method.slot")] = slot
    claim = Claim("type_vtable_changed", "_ZN1C1fEv", decision="BREAKING")
    assert _status(_both(facts[0], facts[1]), claim) == [status]
    # An overload outside the table makes the name as uncertain.
    facts = [_table("C::f", "C::g"), _table("C::g", "C::f")]
    facts[0][Key("_ZN1C1fEi", "function.name")] = "C::f"
    assert _status(_both(facts[0], facts[1]), claim) == ["insufficient_evidence"]


def _omitted(old: dict, new: dict, *claims: Claim, closed: str) -> set[str]:
    sides = (
        _side("old", old, closed=frozenset({closed})),
        _side("new", new, closed=frozenset({closed})),
    )
    return {str(o.key.entity) + "/" + o.key.slot for o in verify(sides, claims).omissions}  # fmt: skip


def test_a_renamed_enumerator_accounts_for_both_its_names() -> None:
    old = {Key("E", "enum.value", s): v for s, v in {"a": 1, "b": 2}.items()}
    new = {Key("E", "enum.value", s): v for s, v in {"c": 1, "b": 2}.items()}
    rename = Claim("enum_member_renamed", "E", "a", "a", "c", "API_BREAK")
    assert _omitted(old, new, rename, closed="enum.value") == set()
    other = replace(rename, old="x", new="y", slot="x")
    assert _omitted(old, new, other, closed="enum.value") == {"E/a", "E/c"}


def test_an_unnamed_record_is_reported_at_its_own_member_only() -> None:
    def facts(first: int, other: int) -> dict:
        return {
            Key("R", "field.offset", "in.x"): first,
            Key("R", "field.offset", "in.y"): 32 - first,
            Key("R", "field.offset", "out.z"): other,
        }

    shape = Claim("type_field_type_changed", "R::in", decision="BREAKING")
    old, new = facts(0, 64), facts(32, 96)
    assert _omitted(old, new, shape, closed="field.offset") == {"R/out.z"}
    elsewhere = replace(shape, entity="S::in")
    assert _omitted(old, new, elsewhere, closed="field.offset") == {
        "R/in.x",
        "R/in.y",
        "R/out.z",
    }


@pytest.mark.parametrize(
    ("claimed", "covered"),
    [("R::o", True), ("R::o.i", True), ("R::o.i.w", False), ("R::o.i.y", False),
     ("R::p", False), ("R::o.i.x", False), ("R::o.j", False)],
)  # fmt: skip
def test_a_nested_offset_is_covered_by_what_encloses_or_pushes_it(
    claimed: str, covered: bool
) -> None:
    """``x`` in ``o.i`` moved. ``w`` before it did not change, ``y`` lies after."""

    def facts(x: int) -> dict:
        at = {"o.i.w": 0, "o.i.x": x, "o.i.y": 256}
        out: dict = {Key("R", "field.offset", s): v for s, v in at.items()}
        return out | {Key("R", "field.type", s): "signed:32" for s in at}

    claim = Claim("type_field_type_changed", claimed, decision="BREAKING")
    left = _omitted(facts(32), facts(64), claim, closed="field.offset")
    assert left == (set() if covered else {"R/o.i.x"})


def test_a_nested_member_that_grew_accounts_for_the_ones_behind_it() -> None:
    def facts(kind: str, x: int) -> dict:
        return {
            Key("R", "field.offset", "o.w"): 0,
            Key("R", "field.type", "o.w"): kind,
            Key("R", "field.offset", "o.x"): x,
        }

    claim = Claim("type_field_type_changed", "R::o.w", decision="BREAKING")
    old, new = facts("signed:32", 32), facts("signed:64", 64)
    assert _omitted(old, new, claim, closed="field.offset") == set()


def test_a_retargeted_typedef_accounts_only_for_functions_it_names() -> None:
    def facts(kind: str) -> dict:
        return {Key(f, "function.params"): (kind,) for f in ("f", "g")} | {
            Key(f, "function.alias", "0"): ("alias:T", "T") for f in ("f", "g")
        }

    claim = Claim("typedef_base_changed", "T", "", "int", "long", affected=("f",))
    old, new = facts("int"), facts("long")
    assert _omitted(old, new, claim, closed="function.params") == {"g/"}


@pytest.mark.parametrize(
    "edited", list(itertools.product((False, True), repeat=3)), ids=str
)
def test_a_retargeted_typedef_accounts_only_for_the_parts_it_spells(
    edited: tuple[bool, bool, bool],
) -> None:
    """``T f(T, short)`` with any of its three parts changed by hand as well."""
    result, first, second = edited

    def facts(base: str, after: bool) -> dict:
        def part(hand: bool) -> tuple[str, tuple | None]:
            return ("float", None) if after and hand else (base, ("alias:T", "T"))

        (returned, r_alias), (param, p_alias) = part(result), part(first)
        out: dict = {
            Key("f", "function.return"): returned,
            Key("f", "function.params"): (
                param,
                "double" if after and second else "short",
            ),
        }
        aliases = {"return": r_alias, "0": p_alias}
        return out | {
            Key("f", "function.alias", slot): alias
            for slot, alias in aliases.items()
            if alias
        }

    claim = Claim("typedef_base_changed", "T", "", "int", "long", affected=("f",))
    old = _side("old", facts("int", False))
    new = _side("new", facts("long", True))
    left = {o.key.aspect for o in verify((old, new), (claim,)).omissions}
    assert ("function.return" in left) is result
    assert ("function.params" in left) is (first or second)
    everything = verify((old, new), ())
    assert not any(k.aspect == "function.alias" for k in everything.differences)


@pytest.mark.parametrize("exported", [True, False])
def test_a_folded_function_is_not_a_missing_one(exported: bool) -> None:
    """GCC keeps the symbol of a function it folds, but no DWARF body."""
    name, symbol = Key("f", "function.name"), Key("f", "symbol.binding")
    closed = frozenset({"*function.name", "*symbol.binding"})
    after = {symbol: "global"} if exported else {}
    sides = (
        _side("old", {name: "f", symbol: "global"}, closed=closed),
        _side("new", after, closed=closed),
    )
    assert (name in verify(sides, ()).differences) is not exported


@pytest.mark.parametrize(
    "offset,kind,expected",
    [
        (0, "float:32", "independently_checked"),
        (0, "signed:8", "contradicted"),
        (32, "float:32", "contradicted"),
    ],
)
def test_a_member_replaced_in_place(offset: int, kind: str, expected: str) -> None:
    """The finding holds only for a new member of another type at the old place."""

    def facts(name: str, at: int, spelled: str) -> dict:
        return {
            Key("R", "field.offset", name): at,
            Key("R", "field.type", name): spelled,
        }

    closed = frozenset({"field.offset", "field.type"})
    sides = (
        _side("old", facts("a", 0, "signed:8"), closed=closed),
        _side("new", facts("b", offset, kind), closed=closed),
    )
    claim = Claim("type_field_type_changed", "R::a", decision="BREAKING")
    (check,) = verify(sides, (claim,)).checks
    assert check.status == expected
    if expected == "independently_checked":
        assert (check.old, check.new) == ("signed:8", kind)


@pytest.mark.parametrize("disputed", ["field.offset", "field.type"])
def test_a_disputed_replacement_confirms_nothing(disputed: str) -> None:
    def facts(name: str, kind: str) -> dict:
        return {Key("R", "field.offset", name): 0, Key("R", "field.type", name): kind}

    closed = frozenset({"field.offset", "field.type"})
    other = {"field.offset": 64, "field.type": "signed:8"}[disputed]
    sides = (
        _side("old", facts("a", "signed:8"), closed=closed),
        _side("new", facts("b", "float:32"), closed=closed),
        _side("new", {Key("R", disputed, "b"): other}, source="b", closed=frozenset()),
    )
    claim = Claim("type_field_type_changed", "R::a", decision="BREAKING")
    assert _status(sides, claim) == ["conflicting_evidence"]


@pytest.mark.parametrize(
    ("retargeted", "written", "left"),
    [
        ("A", "fn(alias:A)", set()),
        ("B", "fn(alias:A)", {"R/m"}),
        # The member was edited as well, so the typedef is not all of it.
        ("A", "fn(alias:A,signed:32)", {"R/m"}),
    ],
)
def test_a_retargeted_typedef_accounts_only_for_members_it_types(
    retargeted: str, written: str, left: set[str]
) -> None:
    def facts(kind: str, how: str = "fn(alias:A)") -> dict:
        return {
            Key("R", "field.type", "m"): kind,
            Key("R", "field.alias", "m"): (how, "A"),
        }

    claim = Claim("typedef_base_changed", retargeted, "", "unsigned", "int")
    old, new = facts("unsigned:32"), facts("signed:32", written)
    assert _omitted(old, new, claim, closed="field.type") == left


def test_a_respelled_member_is_no_difference() -> None:
    def facts(alias: str) -> dict:
        return {
            Key("R", "field.type", "m"): "signed:32",
            Key("R", "field.alias", "m"): (f"alias:{alias}", alias),
        }

    result = verify((_side("old", facts("A")), _side("new", facts("B"))), ())
    assert not result.differences
    assert {k.aspect for k in result.preserved} == {"field.type"}


@pytest.mark.parametrize("symbol", ["ghost", "_ZN1n5ghostEv"])
def test_a_declaration_nothing_exports_is_not_confirmed(symbol: str) -> None:
    """The header decides, whatever else the same report says."""
    added = Claim("func_added", symbol, decision="COMPATIBLE")
    undefined = Claim("public_not_exported", symbol, decision="COMPATIBLE_WITH_RISK")
    assert _status(EVIDENCE, added) == ["contradicted"]
    assert _status(EVIDENCE, added, undefined)[0] == "contradicted"
    header = _side(
        "new",
        {Key("ghost", "header.function"): True},
        source="header",
        closed=frozenset(),
    )
    assert _status((*EVIDENCE, header), added) == ["insufficient_evidence"]
    result = verify((*EVIDENCE, header), ())
    assert result.differences == verify(EVIDENCE, ()).differences


def test_the_verifier_ranks_every_verdict_a_report_can_state() -> None:
    """A verdict added to the product and not here crashed the campaign."""
    stated = set(RELEASE_VERDICT_ORDER) - RELEASE_OPERATIONAL_SENTINELS
    assert list(VERDICTS) == sorted(stated, key=RELEASE_VERDICT_ORDER.__getitem__)


@pytest.mark.parametrize("verdict", VERDICTS)
def test_a_verdict_may_not_be_milder_than_a_checked_finding(verdict: str) -> None:
    result = verify(EVIDENCE, REPORT)
    assert (result.understated(verdict) is None) is (verdict == "BREAKING")
    # A finding nothing confirmed does not count against the verdict.
    ghost = verify(EVIDENCE, (Claim("func_removed", "ghost", decision="BREAKING"),))
    assert ghost.understated(verdict) is None


@pytest.mark.parametrize(
    ("slot", "name", "status"),
    [
        (0, "C::f", "independently_checked"),
        (1, "C::f", "contradicted"),
        (0, "D::f", "contradicted"),
    ],
)
def test_a_slot_with_another_overload(slot: int, name: str, status: str) -> None:
    """The class dump prints both as ``C::f``. The debug information does not."""

    def side(at: Side, symbol: str, slot: int, name: str) -> Evidence:
        facts: dict[Key, Value] = {
            Key("C", "record.vtable"): ("C::f",),
            Key(symbol, "function.name"): name,
            Key(symbol, "method.slot"): slot,
        }
        return _side(at, facts)

    pair = side("old", "_ZN1C1fEc", 0, "C::f"), side("new", "_ZN1C1fEi", slot, name)
    claim = Claim("type_vtable_changed", "C", "", "_ZN1C1fEc", "_ZN1C1fEi", "BREAKING")
    assert _status(pair, claim) == [status]
    # A second source that disagrees on what the claim rests on settles nothing.
    for aspect, other in (("method.slot", 7), ("function.name", "E::f")):
        rival = {Key("_ZN1C1fEi", aspect): other}
        third = _side("new", rival, source="b", closed=frozenset())
        assert _status((*pair, third), claim) == ["conflicting_evidence"]


@pytest.mark.parametrize(
    ("old", "new", "status"),
    [
        ("_ZN1C1fEf, _ZN1C1gEv", "_ZN1C1fEs, _ZN1C1gEv", "independently_checked"),
        # One table said twice, a slot said wrongly, and a method that is none.
        ("_ZN1C1fEf, _ZN1C1gEv", "_ZN1C1fEf, _ZN1C1gEv", "contradicted"),
        ("_ZN1C1fEf, _ZN1C1gEv", "_ZN1C1gEv, _ZN1C1fEs", "contradicted"),
        ("_ZN1C1fEf, _ZN1C1gEv", "_ZN1C1fEs, _ZN1C1hEv", "contradicted"),
    ],
)
def test_a_whole_table_with_another_overload(old: str, new: str, status: str) -> None:
    def side(at: Side, first: str) -> Evidence:
        methods = {first: ("C::f", 0), "_ZN1C1gEv": ("C::g", 1)}
        facts: dict[Key, Value] = {Key("C", "record.vtable"): ("C::f", "C::g")}
        for symbol, (name, slot) in methods.items():
            facts[Key(symbol, "function.name")] = name
            facts[Key(symbol, "method.slot")] = slot
        return _side(at, facts)

    pair = side("old", "_ZN1C1fEf"), side("new", "_ZN1C1fEs")
    claim = Claim("type_vtable_changed", "C", "", old, new, "BREAKING")
    assert _status(pair, claim) == [status]


_MEMBER = Key("R", "field.type", "a")
_WIDTH = Key("R", "field.width", "a")
_PLACE = Key("R", "field.offset", "a")


@pytest.mark.parametrize("old", [None, 1, 8])
@pytest.mark.parametrize("new", [None, 1, 8])
@pytest.mark.parametrize("told", [(None, 1), (None, 8), (1, None), (8, 1), (1, 8)])
def test_a_plain_member_counts_as_having_no_width(
    old: int | None, new: int | None, told: tuple[int | None, int | None]
) -> None:
    """A member that becomes a bit-field, or stops being one, changed width."""
    closed = frozenset({"field.width", "field.type", "field.offset"})
    evidence = tuple(
        Evidence(
            side,
            "dwarf",
            X86,
            {_MEMBER: "int", _PLACE: 0} | ({} if width is None else {_WIDTH: width}),
            closed,
        )
        for side, width in (("old", old), ("new", new))
    )
    said = [f"bits={width}" for width in told]
    claim = Claim("field_bitfield_changed", "R::a", "", *said, "BREAKING")
    expected = "independently_checked" if told == (old, new) else "contradicted"
    if old is new is None:
        # No bit-field on either side, so nothing here measures widths.
        expected = "insufficient_evidence"
    assert _status(evidence, claim) == [expected]


@pytest.mark.parametrize("closed", [True, False])
def test_a_missing_member_is_not_a_member_without_a_width(closed: bool) -> None:
    aspects = frozenset({"field.width", "field.type", "field.offset"})
    aspects = aspects if closed else frozenset()
    other = {Key("R", "field.type", "b"): "int", Key("R", "field.offset", "b"): 0}
    added = {_MEMBER: "int", _PLACE: 32, _WIDTH: 8}
    evidence = (
        Evidence("old", "dwarf", X86, other, aspects),
        Evidence("new", "dwarf", X86, other | added, aspects),
    )
    claim = Claim(
        "field_bitfield_changed", "R::a", "", "bits=None", "bits=8", "BREAKING"
    )
    assert _status(evidence, claim) != ["independently_checked"]


@pytest.mark.parametrize("renamed", [True, False])
@pytest.mark.parametrize("new", [("signed:8",), ("signed:32",)])
def test_a_renamed_export_is_not_refuted_by_equal_parameter_sizes(
    renamed: bool, new: tuple[str, ...]
) -> None:
    """``f(char)`` and ``f(signed char)`` read alike, but the symbol changed."""
    closed = frozenset({"*function.name", "*symbol.binding"})
    symbols = ("_Z1fc", "_Z1fa" if renamed else "_Z1fc")
    evidence = tuple(
        Evidence(
            side,
            "dwarf",
            X86,
            {
                Key(symbol, "function.name"): "f",
                Key(symbol, "function.params"): params,
                Key(symbol, "symbol.binding"): "global",
            },
            closed,
        )
        for side, symbol, params in zip(
            ("old", "new"), symbols, (("signed:8",), new), strict=True
        )
    )
    claim = Claim(
        "func_params_changed", "_Z1fc", "", "(char)", "(signed char)", "BREAKING"
    )
    equal = "insufficient_evidence" if renamed else "contradicted"
    expected = equal if new == ("signed:8",) else "independently_checked"
    assert _status(evidence, claim) == [expected]


def test_a_moved_method_accounts_for_the_table_of_its_own_class() -> None:
    """A finding that names ``C::f`` states a change of ``C``'s table only."""
    sides = _both(_table("C::f", "C::g"), _table("C::g", "C::f"))
    claim = Claim("type_vtable_changed", "_ZN1C1fEv", decision="BREAKING")
    assert verify(sides, (claim,)).omissions == ()
    assert [o.key.entity for o in verify(sides, ()).omissions] == ["C"]
    inherited = _both(
        _table("C::f", "C::g", name="D"), _table("C::g", "C::f", name="D")
    )
    assert [o.key.entity for o in verify(inherited, (claim,)).omissions] == ["D"]
