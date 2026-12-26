# SPDX-License-Identifier: Apache-2.0
"""What a resolved type leaves out decides before "same type" drops a finding,
and a rule that reads one more fact answers over its whole small domain."""

from __future__ import annotations

import itertools

import pytest

from abicheck.checker_policy import ChangeKind, CrossSourceEvolution, Verdict
from abicheck.compare.aggregate_loss import aggregate_losses
from abicheck.compare.enum_underlying import _signedness_change
from abicheck.compare.same_type_slots import ResolvedSlots, _extra_words
from abicheck.compare.template_pattern_arity import _takes_a_pack
from abicheck.model import (
    AbiSnapshot,
    EnumMember,
    EnumType,
    Fact,
    Function,
    Param,
    RecordType,
    TypeField,
)
from abicheck.model.abi_fundamental import AbiFundamental, FundamentalEncoding
from abicheck.model.change import Change
from abicheck.model.resolved_type import parameter_slot, slot_key
from abicheck.model.source_name_table import AGGREGATE
from abicheck.model.vocabulary import AccessLevel
from abicheck.policy.classification import (
    excluded_from_verdict_as_persistent_hygiene,
    policy_kind_sets,
)

# C++17 [except.spec]: the operand, not the spelling, says whether it may throw.
_THROWS = {
    "": True,
    " noexcept(false)": True,
    " noexcept( 0 )": True,
    " noexcept": False,
    " noexcept(true)": False,
}
_CALLBACKS = [
    (f"void (*)(void (*)(){inner}){outer}", (_THROWS[inner], _THROWS[outer]))
    for inner, outer in itertools.product(_THROWS, repeat=2)
]


@pytest.mark.parametrize("old", _CALLBACKS)
def test_noexcept_is_compared_where_it_stands(old: tuple[str, tuple]) -> None:
    for new in _CALLBACKS:
        same = _extra_words(old[0]) == _extra_words(new[0])
        assert same is (old[1] == new[1]), (old[0], new[0])


def _side(written: str, fact: AbiFundamental | None) -> AbiSnapshot:
    parameter = Param("x", written, type_abi_fact=Fact.present(fact) if fact else None)
    side = AbiSnapshot(
        "l", "1", functions=[Function("f", "f", "int", params=[parameter])]
    )
    side.resolved_slot_types = {slot_key(parameter_slot(0), "f"): "long double"}
    return side


_FORMATS = (
    None,
    AbiFundamental(FundamentalEncoding.X87_EXTENDED, 16, 16),
    AbiFundamental(FundamentalEncoding.FLOAT, 8, 8),
    AbiFundamental(FundamentalEncoding.IEEE_BINARY128, 16, 16),
)


@pytest.mark.parametrize("old", _FORMATS)
@pytest.mark.parametrize("new", _FORMATS)
def test_one_name_in_two_formats_is_not_one_type(old, new) -> None:
    slots = ResolvedSlots(_side("long double", old), _side("ld_t", new))
    key = slot_key(parameter_slot(0), "f")
    proved_different = old is not None and new is not None and old != new
    assert slots.same(key, "long double", "ld_t") is not proved_different


_ALIASED = {  # exact type behind a one-word alias
    "plain": "void (*)(int)",
    "same": "void (*)(int)",
    "never": "void (*)(int) noexcept",
    "refers": "int (*C::*)(int) noexcept",
}


@pytest.mark.parametrize("old", _ALIASED)
@pytest.mark.parametrize("new", _ALIASED)
@pytest.mark.parametrize(
    "fact", ["resolved_callable_type", "resolved_member_pointer_type"]
)
def test_an_alias_does_not_hide_noexcept(old: str, new: str, fact: str) -> None:
    """The resolved slot of each side is the one CastXML gives: no ``noexcept``."""
    sides = []
    for alias in (old, new):
        parameter = Param("x", alias, **{fact: _ALIASED[alias]})
        side = AbiSnapshot(
            "l", "1", functions=[Function("f", "f", "int", params=[parameter])]
        )
        side.resolved_slot_types = {slot_key(parameter_slot(0), "f"): "{(int)->void}*"}
        sides.append(side)
    throws = ["noexcept" not in _ALIASED[alias] for alias in (old, new)]
    expected = old != new and throws[0] is throws[1]
    assert ResolvedSlots(*sides).same_parameters("f") is expected


@pytest.mark.parametrize(
    "resolved", ["resolved_member_pointer_type", "resolved_member_pointer_reference"]
)
@pytest.mark.parametrize("words", ["noexcept", ""])
@pytest.mark.parametrize("before_first", [False, True])
def test_an_alias_inside_a_member_pointer_does_not_hide_noexcept(
    resolved: str, words: str, before_first: bool
) -> None:
    """``int (D::*)(Callback &)`` says the same on both sides when only the
    target of ``Callback`` changed; the fully resolved type tells them apart."""
    plain, changed = "int (D::*)(int (&)(int))", f"int (D::*)(int (&)(int) {words})"
    pair = (changed, plain) if before_first else (plain, changed)
    sides = []
    for alias, target in zip(("Old", "New"), pair, strict=True):
        parameter = Param(
            "x",
            alias,
            resolved_callable_type="int (D::*)(Callback &)",
            **{resolved: target},
        )
        side = AbiSnapshot(
            "l", "1", functions=[Function("f", "f", "int", params=[parameter])]
        )
        side.resolved_slot_types = {
            slot_key(parameter_slot(0), "f"): "{({(int)->int}&)->int} D::*"
        }
        sides.append(side)
    assert ResolvedSlots(*sides).same_parameters("f") is (words == "")


@pytest.mark.parametrize("exact", [False, True])
def test_a_hidden_change_is_told_once(exact: bool) -> None:
    """In the front end's own words where it has them, else in the resolved ones."""
    sides = []
    for owner in ("A", "B"):
        words = {"resolved_member_pointer_type": f"int (*D::*)({owner})"}
        parameter = Param("x", "Slot", **(words if exact else {}))
        side = AbiSnapshot(
            "l", "1", functions=[Function("f", "f", "int", params=[parameter])]
        )
        side.resolved_slot_types = {
            slot_key(parameter_slot(0), "f"): f"{{({owner})->int}}* D::*"
        }
        sides.append(side)
    slots = ResolvedSlots(*sides)
    raw = tuple(f"{{({owner})->int}}* D::*" for owner in "AB")
    shown = tuple(f"int (*D::*)({owner})" for owner in "AB")
    # The front end knew more of one side: only the pair tells the two apart.
    partial = shown[0], shown[1] + " noexcept"
    texts = {("Slot", "Slot"), raw, partial} | ({shown} if exact else set())
    kept = {t for t in texts if not slots.retells("f", t, texts)}
    assert kept == ({shown} if exact else {raw, partial})


def test_values_that_are_no_types_are_not_one_type() -> None:
    slots = ResolvedSlots(_side("long double", None), _side("long double", None))
    key = slot_key(parameter_slot(0), "f")
    assert slots.same(key, "long double", "long double")
    assert not slots.same(key, "x87_extended (16 bytes)", "float (8 bytes)")


@pytest.mark.parametrize("scoped", itertools.product([False, True], repeat=2))
@pytest.mark.parametrize("types", itertools.permutations(["int", "unsigned int"]))
@pytest.mark.parametrize("values", [(0, 1), (-1, 1)])
def test_a_sign_the_compiler_picks_is_not_a_written_change(
    scoped: tuple[bool, bool], types: tuple[str, str], values: tuple[int, int]
) -> None:
    old, new = (
        EnumType(
            "E",
            [EnumMember(f"m{i}", v) for i, v in enumerate(values)],
            underlying_type=underlying,
            is_scoped=is_scoped,
        )
        for underlying, is_scoped in zip(types, scoped, strict=True)
    )
    # GCC and Clang give an unscoped enum ``int`` only for a negative value.
    picked = "int" if min(values) < 0 else "unsigned int"
    silent = scoped[0] != scoped[1] and types[scoped.index(False)] == picked
    assert bool(_signedness_change(old, new)) is not silent


@pytest.mark.parametrize("access", list(AccessLevel))
@pytest.mark.parametrize("known", [False, True])
def test_a_new_hidden_member_ends_aggregate_initialization(
    access: AccessLevel, known: bool
) -> None:
    name = "a" if known else "tail"
    record = RecordType(
        "W",
        kind="struct",
        fields=[TypeField("a", "int"), TypeField(name, "char", access=access)],
    )
    before = {f"{AGGREGATE}W": '{"members": ["a"]}'}
    found = list(aggregate_losses(before, {}, {"W": record}))
    hidden = access in (AccessLevel.PRIVATE, AccessLevel.PROTECTED)
    assert [c.kind for c in found] == (
        [ChangeKind.AGGREGATE_INITIALIZATION_LOST] if hidden and not known else []
    )


@pytest.mark.parametrize(
    ("symbol", "stem", "pack"),
    [
        ("_Z1fR3SigIJifEE", "n::Sig", True),
        ("_Z1fR3SigIiJifEE", "Sig", True),
        ("_Z1fR3SigIifE", "Sig", False),
        ("_Z1fR4XSigIJifEE", "Sig", False),
        ("_Z1fR13SigIJifEE", "Sig", False),
    ],
)
def test_a_parameter_pack_is_read_off_the_symbol(
    symbol: str, stem: str, pack: bool
) -> None:
    assert _takes_a_pack(stem, [[], [Function("f", symbol, "void")]]) is pack


@pytest.mark.parametrize("verdict", list(Verdict))
@pytest.mark.parametrize("evolution", [None, *CrossSourceEvolution])
def test_persistent_debt_scores_only_when_it_breaks(
    verdict: Verdict, evolution: CrossSourceEvolution | None
) -> None:
    change = Change(
        kind=ChangeKind.EXPORTED_NOT_PUBLIC,
        symbol="s",
        description="",
        cross_source_evolution=evolution,
        effective_verdict=verdict,
    )
    harmless = verdict in (Verdict.COMPATIBLE, Verdict.COMPATIBLE_WITH_RISK)
    if verdict is Verdict.NO_CHANGE:
        pytest.skip("no finding resolves to NO_CHANGE")
    assert excluded_from_verdict_as_persistent_hygiene(
        change, *policy_kind_sets("strict_abi")
    ) is (harmless and evolution is CrossSourceEvolution.PERSISTENT)
