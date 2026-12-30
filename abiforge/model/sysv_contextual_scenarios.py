# SPDX-License-Identifier: Apache-2.0
"""A deployment contract for specific findings in a two-build comparison."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from abiforge.model.sysv_contextual import ConditionalFinding
from abiforge.model.sysv_contextual_contracts import CONTEXT_RULES, Outcome


@dataclass(frozen=True)
class Scenario:
    name: str
    check: str
    component: str
    subject: str
    facts: dict[str, bool]
    loaded_dependents: tuple[str, ...] = ()
    new_observation: str | None = None

    @property
    def target(self) -> tuple[str, str, str]:
        return self.check, self.component, self.subject


@dataclass(frozen=True)
class Fact:
    value: bool
    source: str


@dataclass(frozen=True)
class Verdict:
    scenario: str
    target: tuple[str, str, str]
    finding: ConditionalFinding | None
    outcome: Outcome
    facts: dict[str, Fact]
    missing_facts: tuple[str, ...]
    unknown_reason: str | None
    reachable_from_builds: bool = False

    @classmethod
    def unobserved(cls, scenario: Scenario) -> Verdict:
        return cls(
            scenario.name,
            scenario.target,
            None,
            Outcome.UNKNOWN,
            {
                name: Fact(value, "deployment contract")
                for name, value in scenario.facts.items()
            },
            (),
            "finding_not_observed",
        )


@dataclass(frozen=True)
class Reachability:
    """Observations for one supported route, after checking its applicability."""

    scenario: str
    evidence: Literal["paired_artifacts", "native_control"]
    old_expected: object
    old: object
    new: object
    target: tuple[str, str, str] | None = None

    @property
    def breaks(self) -> bool:
        return self.old == self.old_expected and self.new != self.old_expected


def existential_verdict(witnesses: list[Reachability]) -> str:
    return "BREAKING" if any(route.breaks for route in witnesses) else "UNKNOWN"


def artifact_witnesses(verdicts: list[Verdict]) -> list[Reachability]:
    return [
        Reachability(
            row.scenario,
            "paired_artifacts",
            row.finding.old,
            row.finding.old,
            row.finding.new,
            row.target,
        )
        for row in verdicts
        if row.finding is not None
        and row.reachable_from_builds
        and row.outcome == Outcome.BREAKING
    ]


def _row(value: Any) -> Scenario:
    required = {"name", "check", "component", "subject", "facts"}
    if (
        not isinstance(value, dict)
        or not required <= value.keys()
        or value.keys() - required - {"loaded_dependents", "new_observation"}
    ):
        raise ValueError("scenario needs name, check, component, subject and facts")
    for key in required - {"facts"}:
        if not isinstance(value[key], str) or not value[key].strip():
            raise ValueError(f"scenario {key} must be a nonempty string")
    rule = CONTEXT_RULES.get(value["check"])
    if rule is None:
        raise ValueError(f"unknown check {value['check']!r}")
    facts = value["facts"]
    if not isinstance(facts, dict) or any(
        type(item) is not bool for item in facts.values()
    ):
        raise ValueError("scenario facts must map names to booleans")
    if extra := facts.keys() - rule.facts:
        raise ValueError(f"{value['name']}: unknown facts: {', '.join(sorted(extra))}")
    dependents = value.get("loaded_dependents", [])
    if (
        not isinstance(dependents, list)
        or any(not isinstance(role, str) or not role.strip() for role in dependents)
        or len(set(dependents)) != len(dependents)
    ):
        raise ValueError("loaded_dependents must be unique component roles")
    if dependents and value["check"] != "static-guard-unversioned-needed-fallback":
        raise ValueError(
            "loaded_dependents applies only to static-guard-unversioned-needed-fallback"
        )
    observation = value.get("new_observation")
    if observation is not None and not isinstance(observation, str):
        raise ValueError("new_observation must be the exact finding observation text")
    return Scenario(
        value["name"],
        value["check"],
        value["component"],
        value["subject"],
        facts,
        tuple(dependents),
        observation,
    )


def parse_contract(payload: Any) -> list[Scenario]:
    if (
        not isinstance(payload, dict)
        or payload.keys() != {"version", "scenarios"}
        or type(payload["version"]) is not int
        or payload["version"] != 1
        or not isinstance(payload["scenarios"], list)
    ):
        raise ValueError("expected a version 1 contract with a scenarios array")
    scenarios = [_row(value) for value in payload["scenarios"]]
    names = {(scenario.target, scenario.name) for scenario in scenarios}
    if len(names) != len(scenarios):
        raise ValueError("duplicate scenario name for the same finding")
    return scenarios


def evaluate_scenario(
    finding: ConditionalFinding,
    scenario: Scenario,
    artifact_facts: dict[str, Fact],
) -> Verdict:
    facts = {
        name: Fact(value, "deployment contract")
        for name, value in scenario.facts.items()
    }
    for name, derived in artifact_facts.items():
        if name in facts and facts[name].value is not derived.value:
            raise ValueError(f"{scenario.name}: {name} contradicts {derived.source}")
        facts[name] = derived
    outcome, missing = CONTEXT_RULES[finding.check].evaluate(
        {name: fact.value for name, fact in facts.items()}
    )
    reason = None
    if outcome is Outcome.UNKNOWN:
        reason = "missing_context_facts" if missing else "outside_certified_scenarios"
    return Verdict(
        scenario.name,
        scenario.target,
        finding,
        outcome,
        dict(sorted(facts.items())),
        missing,
        reason,
    )
