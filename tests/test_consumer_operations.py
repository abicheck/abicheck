# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Every breaking kind names the step of an already-built consumer it breaks.

The kind -> step table and the kind -> ABI rule table are
written from different sides and meet at the rule -> step partition. The rule
list itself comes from the Linux inventory document, not from either table.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from abicheck.model.change_catalog.assembled import BREAKING_KINDS
from abiforge.checkers import operation_mapping as om
from abiforge.checkers.consumer_operations import (
    CONSUMER_OPERATIONS,
    ConsumerOperation as Op,
    build_consumer_operations,
    consumer_operations,
)
from abiforge.model.linux_coverage_map import obligations
from abiforge.model.operation_inventory import RELATED, STEPS
from abiforge.operators import OP_BY_NAME


def test_exactly_the_breaking_kinds_name_a_step() -> None:
    assert set(CONSUMER_OPERATIONS) == {k.value for k in BREAKING_KINDS}
    # The accessor takes member names.
    assert all(consumer_operations(k.name) for k in BREAKING_KINDS)
    assert set(Op) == {step for steps in CONSUMER_OPERATIONS.values() for step in steps}


def test_a_duplicate_or_empty_row_is_an_error() -> None:
    row = (frozenset({Op.BIND}), ("a",))
    with pytest.raises(ValueError, match="more than one"):
        build_consumer_operations([row, row])
    with pytest.raises(ValueError, match="no consumer step"):
        build_consumer_operations([(frozenset(), ("a",))])


def test_every_local_abi_rule_belongs_to_one_step() -> None:
    assert STEPS.keys() == {op.value for op in Op}
    rules = [rule for step in STEPS.values() for rule in step.rules]
    assert sorted(rules) == sorted(k for k in obligations() if "×" not in k)


def test_every_breaking_kind_has_a_rule_or_a_stated_reason() -> None:
    placed = [*om.KIND_RULES]
    for table in (om.OTHER_PROFILE, om.NO_RULE):
        placed += [k for kinds in table.values() for k in kinds.split()]
    assert len(placed) == len(set(placed))
    assert om.breaking_kinds() <= set(placed)
    assert not om.mapping()["missing_kinds"]


def test_both_tables_agree_on_the_step() -> None:
    assert om.conflicts() == {}


@pytest.mark.parametrize(
    "kind", ["FUNC_REMOVED", "TYPE_SIZE_CHANGED", "FUNC_CV_CHANGED"]
)
def test_a_wrong_rule_is_reported_as_a_conflict(monkeypatch, kind) -> None:
    monkeypatch.setitem(om.KIND_RULES, kind, ("V1",))
    assert om.conflicts().keys() == {kind}
    assert om.conflicts()[kind]["by_rule"] == ["follow-class-tables"]


def test_moving_a_rule_to_another_step_is_reported(monkeypatch) -> None:
    monkeypatch.setitem(
        STEPS, "load-image", replace(STEPS["load-image"], rules=("D3",))
    )
    bind = STEPS["bind-symbol"]
    monkeypatch.setitem(STEPS, "bind-symbol", replace(bind, rules=(*bind.rules, "S3")))
    assert "IMPORTED_SYMBOL_UNPROVIDED" in om.conflicts()


def test_a_rules_own_edit_expects_a_kind_of_that_rule() -> None:
    """``RELATED`` was chosen per rule, before the kind -> rule table existed."""
    missing = set()
    for rule, name in RELATED.items():
        op = OP_BY_NAME[name]
        expected = set(op.expected).union(*op.any_of)
        if not any(rule in om.KIND_RULES.get(kind, ()) for kind in expected):
            missing.add(rule)
    # E4 shares E3's edit, which changes the handler match, not the unwinding.
    assert missing == {"E4"}


def test_open_places_stay_visible() -> None:
    report = om.mapping()
    assert report["rules_without_kind"] == []
    assert report["rules_without_breaking_kind"] == ["D3", "E4", "R1"]
    # The psABI and Itanium documents do not govern constants compiled into a client.
    assert report["steps_without_rule"] == ["use-compiled-value"]


# Itanium manglings g++ and clang++ give ``f``; the C name never changes.
@pytest.mark.parametrize(
    ("old", "new", "kind"),
    [
        ("_Z1fi", "_Z1fl", "func_params_changed"),
        ("_Z1fi", "_Z1fiz", "func_variadic_added"),
        ("_Z1fPi", "_Z1fPPi", "param_pointer_level_changed"),
        ("_Z1fDB32_", "_Z1fDB40_", "bit_int_width_changed"),
        ("_Z1fPi", "_Z1fPU7_Atomici", "atomic_qualifier_changed"),
        ("_Z1fe", "_Z1fg", "long_double_abi_changed"),
        ("_Z1fIiEiT_", "_Z1fIiElT_", "func_return_changed"),
    ],
)
def test_a_kind_that_renames_the_cxx_symbol_can_fail_at_the_lookup(old, new, kind):
    assert old != new
    assert Op.BIND in CONSUMER_OPERATIONS[kind]


# A class the client derives names the library's thunk, whose name spells the
# offset of the base it adjusts to.
@pytest.mark.parametrize(
    "kind",
    [
        "VTABLE_THUNK_OFFSET_CHANGED",
        "VTABLE_THUNK_SET_CHANGED",
        "BASE_CLASS_OFFSET_CHANGED",
        "BASE_CLASS_POSITION_CHANGED",
        "BASE_CLASS_VIRTUAL_CHANGED",
        "TYPE_BASE_CHANGED",
    ],
)
def test_a_moved_base_can_fail_at_the_thunks_name(kind: str) -> None:
    lost = "run hier [gcc]: exit 0 -> 127 (undefined symbol: _ZThn16_N2MI2f2Ev)"
    crash = "run hier [gcc]: exit 0 -> -11"
    assert om.unexplained_failures([kind], [lost, crash]) == []


LOST = "run call [gcc]: exit 0 -> 127 (undefined symbol: _Z1fi)"
UNVERSIONED = "run call [gcc]: exit 0 -> 1 (version `V1' not found)"
REFUSED = "run call [gcc]: exit 0 -> 1 (ASan runtime does not come first)"
MISSING = "run call [gcc]: exit 0 -> 127 (error while loading shared libraries: l.so)"
WRONG = "run call [gcc]: output 1 -> 2"
CRASH = "run call [gcc]: exit 0 -> -11"


@pytest.mark.parametrize(
    ("kinds", "signals", "stray"),
    [
        (["FUNC_REMOVED"], [LOST, UNVERSIONED], []),
        (["FUNC_REMOVED"], [LOST, WRONG], [WRONG]),
        (["TYPE_SIZE_CHANGED"], [WRONG, CRASH], []),
        (["TYPE_SIZE_CHANGED"], [LOST, WRONG], [LOST]),
        (["TYPE_SIZE_CHANGED", "FUNC_REMOVED"], [LOST, WRONG], []),
        (["FUNC_PARAMS_CHANGED"], [LOST, WRONG], []),
        (["SANITIZER_RUNTIME_REQUIRED"], [REFUSED, MISSING], []),
        (["TYPE_SIZE_CHANGED"], [REFUSED, MISSING], [REFUSED, MISSING]),
        # Nothing breaking was reported, so nothing was declared.
        (["FUNC_ADDED"], [LOST], []),
        # Neither a warning, a probe nor a recompile is a client that failed.
        (
            ["FUNC_REMOVED"],
            [
                "run data [gcc]: loader diagnostics: Symbol `g' has different size",
                "layout sizeof(rec): 24 -> 32",
                "source call: error",
            ],
            [],
        ),
    ],
)
def test_an_observed_failure_must_be_at_a_declared_step(kinds, signals, stray):
    assert om.unexplained_failures(kinds, signals) == stray
