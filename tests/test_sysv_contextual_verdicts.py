# SPDX-License-Identifier: Apache-2.0
"""Check verdicts against independent contextual controls in the SysV inventory."""

from __future__ import annotations

from itertools import product

import pytest

from abicheck.model.elf_facts import ElfImport, ElfMetadata
from abiforge.checkers.sysv_contextual import _artifact_facts
from abiforge.model.sysv_contextual import observation
from abiforge.model.sysv_contextual_contracts import CONTEXT_RULES, Outcome
from abiforge.model.sysv_contextual_scenarios import (
    Fact,
    Reachability,
    Scenario,
    evaluate_scenario,
    existential_verdict,
    parse_contract,
)
from tests._sysv_contextual_facts import CONTROLS, expected_outcomes, traces


def test_existential_verdict_requires_the_supported_old_result() -> None:
    safe = Reachability("safe route", "native_control", 0, 0, 0)
    unreachable = Reachability("failed baseline", "native_control", 0, 2, 1)
    broken = Reachability("broken route", "native_control", 0, 0, 1)
    assert existential_verdict([safe, unreachable]) == "UNKNOWN"
    assert existential_verdict([safe, unreachable, broken]) == "BREAKING"


def test_every_contextual_class_has_verdict_controls() -> None:
    assert set(CONTEXT_RULES) == set(CONTROLS) == set(traces())


@pytest.mark.parametrize("check", CONTROLS)
def test_contextual_verdicts_match_native_controls(check: str) -> None:
    fixed, scenarios = CONTROLS[check]
    target = observation(
        check, "provider", "subject", "old", "new", "condition", "fact"
    )
    rule = CONTEXT_RULES[check]
    expected = expected_outcomes(traces()[check])
    assert scenarios.keys() == expected.keys()
    assert set(expected.values()) == {True, False}
    for name, facts in scenarios.items():
        verdict = evaluate_scenario(
            target, Scenario(name, check, "provider", "subject", fixed | facts), {}
        )
        assert verdict.outcome == (
            Outcome.BREAKING if expected[name] else Outcome.COMPATIBLE
        )
        assert not verdict.missing_facts
    assert rule.evaluate({}) == (Outcome.UNKNOWN, tuple(sorted(rule.facts)))


@pytest.mark.parametrize("check", CONTEXT_RULES)
def test_contextual_rules_never_prove_conflicting_verdicts(check: str) -> None:
    rule = CONTEXT_RULES[check]
    keys = sorted(rule.facts)
    complete = {}
    for values in product((False, True), repeat=len(keys)):
        assignment = dict(zip(keys, values, strict=True))
        breaks = any(
            all(assignment[key] == value for key, value in clause)
            for clause in rule.breaking
        )
        compatible = any(
            all(assignment[key] == value for key, value in clause)
            for clause in rule.compatible
        )
        assert not (breaks and compatible)
        complete[values] = (
            Outcome.BREAKING
            if breaks
            else Outcome.COMPATIBLE
            if compatible
            else Outcome.UNKNOWN
        )
    for partial in product((False, True, None), repeat=len(keys)):
        given = {
            key: value
            for key, value in zip(keys, partial, strict=True)
            if value is not None
        }
        outcome, missing = rule.evaluate(given)
        assert not set(missing) & given.keys()
        if outcome is not Outcome.UNKNOWN:
            assert all(
                result is outcome
                for values, result in complete.items()
                if all(
                    known is None or known is actual
                    for known, actual in zip(partial, values, strict=True)
                )
            )


def test_native_facts_discharge_a_pinning_condition_and_cannot_be_overridden() -> None:
    check = "hidden-tls-pending-dlclose"
    finding = observation(
        check, "provider", "arm", "registered", "omitted", "close", "pin"
    )
    scenario = Scenario("declared", check, "provider", "arm", {})
    facts = _artifact_facts(
        finding,
        scenario,
        {"provider": ElfMetadata(dynamic_flags=frozenset({"NODELETE"}))},
    )
    assert facts == {"replacement_nodelete": Fact(True, "replacement ELF DT_FLAGS_1")}
    assert evaluate_scenario(finding, scenario, facts).outcome is Outcome.COMPATIBLE
    with pytest.raises(ValueError, match="contradicts"):
        evaluate_scenario(
            finding,
            Scenario("bad", check, "provider", "arm", {"replacement_nodelete": False}),
            facts,
        )
    assert _artifact_facts(finding, scenario, {"provider": ElfMetadata()}) == {}


def test_loaded_dependent_and_elf_needs_discharge_version_condition() -> None:
    check = "static-guard-unversioned-needed-fallback"
    finding = observation(
        check, "provider", "entry@V1", "unversioned", "missing version", "load", "need"
    )
    scenario = Scenario("declared", check, "provider", "entry@V1", {}, ("app",))
    provider = ElfMetadata(soname="lib.so", versions_defined=["V2"])
    app = ElfMetadata(
        needed=["lib.so"],
        strong_version_needs={("lib.so", "V1")},
        imports=[ElfImport("entry", version="V1", version_soname="lib.so")],
    )
    build = {"provider": provider, "app": app}
    facts = _artifact_facts(finding, scenario, build)
    assert evaluate_scenario(finding, scenario, facts).outcome is Outcome.BREAKING
    duplicate_soname = build | {"another": ElfMetadata(soname="lib.so")}
    assert not _artifact_facts(finding, scenario, duplicate_soname)


def test_contract_rejects_truthy_non_booleans_and_unrecognized_facts() -> None:
    row = {
        "name": "required",
        "check": "hidden-dynamic-cast",
        "component": "provider",
        "subject": "entry",
    }
    assert parse_contract(
        {
            "version": 1,
            "scenarios": [row | {"facts": {"requires_cast_to_affected_target": False}}],
        }
    )[0].facts == {
        "requires_cast_to_affected_target": False,
    }
    with pytest.raises(ValueError, match="booleans"):
        parse_contract(
            {
                "version": 1,
                "scenarios": [
                    row | {"facts": {"requires_cast_to_affected_target": "false"}}
                ],
            }
        )
    with pytest.raises(ValueError, match="unknown facts"):
        parse_contract(
            {"version": 1, "scenarios": [row | {"facts": {"right_type": True}}]}
        )
