# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Check a pack against the ChangeKind catalog and ADR-093 (ADR-098 D3).

Returns every problem, so a regenerated pack reports all drift at once.
"""

from __future__ import annotations

from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.observability import (
    Arch,
    EvidenceConfig,
    Observability,
    Platform,
)
from abicheck.model.knowledge.rules import KnowledgePack, Rule


def _spell(cfg: EvidenceConfig) -> str:
    return "{" + ",".join(sorted(s.value for s in cfg)) + "}"


def _applicable(rule: Rule, entries: tuple[Observability, ...]) -> list[Observability]:
    platforms = frozenset(Platform(p) for p in rule.conditions.get("platform", ()))
    arches = frozenset(Arch(a) for a in rule.conditions.get("arch", ()))
    out = []
    for obs in entries:
        cond = obs.condition
        if cond is None:
            out.append(obs)
            continue
        if platforms and cond.platform is not None and not (platforms & cond.platform):
            continue
        if arches and cond.arch is not None and not (arches & cond.arch):
            continue
        out.append(obs)
    return out


def _rule_problems(rule: Rule) -> list[str]:
    where = f"rule {rule.id}"
    problems: list[str] = []
    for axis, enum in (("platform", Platform), ("arch", Arch)):
        for value in rule.conditions.get(axis, ()):
            try:
                enum(value)
            except ValueError:
                problems.append(f"{where}: unknown {axis} {value!r}")
    if problems:
        return problems
    for name in rule.predicts:
        try:
            kind = ChangeKind[name]
        except KeyError:
            problems.append(f"{where}: {name} is not a ChangeKind")
            continue
        meta = REGISTRY.get(kind)
        if meta is None:
            problems.append(f"{where}: {name} has no catalog entry")
            continue
        declared = meta.observable_at
        if not isinstance(declared, tuple):
            problems.append(f"{where}: {name} has no declared observable_at")
            continue
        entries = _applicable(rule, declared)
        if not entries:
            problems.append(
                f"{where}: {name} is not observable under the rule's conditions"
            )
            continue
        for cfg in rule.observable_at:
            if not any(obs.observes(cfg) for obs in entries):
                problems.append(
                    f"{where}: {_spell(cfg)} widens {name}'s observable_at; "
                    "each configuration must contain a declared alternative"
                )
    return problems


def validate_pack(pack: KnowledgePack) -> list[str]:
    """Every catalog disagreement in *pack*; empty means the pack is consistent."""
    return [p for rule in pack.rules for p in _rule_problems(rule)]
