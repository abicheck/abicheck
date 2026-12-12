# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Probable causes: which witnessed rule explains a group of recorded findings (ADR-098 D5).

A ``finding_signature`` rule fires when its named shape
(:data:`abicheck.compare.knowledge_causes.SHAPES`) matches findings the
comparison recorded, under any disposition. Each match becomes one entry
naming the rule, the findings it explains, the consumer outcome its witness
established and the remedy. Report-only: no finding is created, removed or
reclassified, and the verdict is untouched (D4).
"""

from __future__ import annotations

from collections.abc import Iterable

from abicheck.compare.knowledge_causes import SHAPES
from abicheck.model.change import Change
from abicheck.model.change_catalog.observability import EvidenceConfig
from abicheck.model.knowledge.rules import KnowledgePack
from abicheck.policy.knowledge_predictions import (
    UNKNOWN_TOOLCHAIN,
    Toolchain,
    applies,
    scope_of,
)


def probable_causes(
    pack: KnowledgePack,
    recorded: Iterable[Change],
    platforms: frozenset[str],
    evidence: EvidenceConfig,
    toolchain: Toolchain = UNKNOWN_TOOLCHAIN,
) -> list[dict[str, object]]:
    """One entry per match of an applicable ``finding_signature`` rule's shape.

    A rule known not to cover the run's compiler is left out; every other
    entry carries its ``toolchain_scope`` (D8). A rule none of whose
    ``observable_at`` configurations the run's *evidence* covers is left out
    too: its shape reads findings whose meaning depends on that evidence
    (``*_ELF_ONLY`` means "no public header declares it" only when headers
    were given), and the blind-spot list already names it.
    """
    changes = list(recorded)
    out: list[dict[str, object]] = []
    for rule in pack.rules:
        if rule.trigger_form != "finding_signature" or not applies(rule, platforms):
            continue
        if not any(cfg <= evidence for cfg in rule.observable_at):
            continue
        scope = scope_of(rule, toolchain)
        if scope == "out_of_scope":
            continue
        for group in SHAPES[rule.trigger["shape"]](changes):
            entry: dict[str, object] = {
                "rule": rule.id,
                "findings": [{"kind": c.kind.name, "symbol": c.symbol} for c in group],
                "consumer_outcome": rule.consumer_outcome,
                "toolchain_scope": scope,
            }
            if rule.remedy:
                entry["remedy"] = rule.remedy
            out.append(entry)
    return out
