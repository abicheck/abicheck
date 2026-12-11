# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Predictions vs observations: what a recorded build-flag change should cause (ADR-098 D5).

A ``flag_delta`` rule names the build-data option keys of its flag. When the
build-data diff recorded a change to one of them, under any disposition, the
rule predicts its change kinds, and each kind gets one outcome:

* ``confirmed``: a finding of that kind was recorded in this comparison;
* ``not_observed``: the run could observe the kind and recorded none. The flag
  changes only the types it affects (padded records, enums without a fixed
  type), so this is not evidence that the rule is wrong;
* ``unobservable_here``: no configuration that observes the kind fits the
  run's evidence, so the comparison cannot say either way.

The trigger is a finding that was already recorded; this module never creates,
removes or reclassifies a finding and never touches the verdict.
"""

from __future__ import annotations

from collections.abc import Iterable

from abicheck.model.change import Change
from abicheck.model.change_catalog.observability import EvidenceConfig
from abicheck.model.knowledge import KnowledgePack, Rule

#: The ``symbol`` prefix of a build-data option finding (``build_diff``).
BUILD_OPTION_PREFIX = "build-option:"


def _spell(cfg: EvidenceConfig) -> str:
    return "{" + ",".join(sorted(s.value for s in cfg)) + "}"


def applies(rule: Rule, platforms: frozenset[str]) -> bool:
    """A rule applies unless it names platforms and the run saw only others."""
    named = rule.conditions.get("platform", ())
    return not named or not platforms or bool(platforms & set(named))


def _outcomes(
    rule: Rule, evidence: EvidenceConfig, recorded_kinds: frozenset[str]
) -> list[dict[str, object]]:
    observable = any(cfg <= evidence for cfg in rule.observable_at)
    out: list[dict[str, object]] = []
    for kind in rule.predicts:
        if not observable:
            closest = min(
                rule.observable_at, key=lambda c: (len(c - evidence), _spell(c))
            )
            out.append(
                {
                    "kind": kind,
                    "outcome": "unobservable_here",
                    "missing": sorted(s.value for s in closest - evidence),
                }
            )
        elif kind in recorded_kinds:
            out.append({"kind": kind, "outcome": "confirmed"})
        else:
            out.append({"kind": kind, "outcome": "not_observed"})
    return out


def predictions(
    pack: KnowledgePack,
    recorded: Iterable[Change],
    evidence: EvidenceConfig,
    platforms: frozenset[str],
) -> list[dict[str, object]]:
    """One entry per applicable rule whose build-data option change was recorded."""
    changes = list(recorded)
    kinds = frozenset(c.kind.name for c in changes)
    by_symbol: dict[str, list[Change]] = {}
    for c in changes:
        by_symbol.setdefault(c.symbol, []).append(c)
    out: list[dict[str, object]] = []
    for rule in pack.rules:
        if rule.trigger_form != "flag_delta" or not applies(rule, platforms):
            continue
        seen = [
            {"option": key, "old": c.old_value, "new": c.new_value}
            for key in rule.trigger.get("build_options", ())
            for c in by_symbol.get(BUILD_OPTION_PREFIX + key, ())
        ]
        if not seen:
            continue
        entry: dict[str, object] = {
            "rule": rule.id,
            "flag": rule.trigger["flag"],
            "build_changes": seen,
            "predicted": _outcomes(rule, evidence, kinds),
        }
        if arch := rule.conditions.get("arch"):
            entry["arch"] = list(arch)
        out.append(entry)
    return out
