# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Blind spots: witnessed causes this run's evidence cannot observe (ADR-098 D5).

A rule in the knowledge pack names the evidence configurations that observe
its predicted change kinds. When none of them fits inside what the run had,
the run cannot see that cause at all, and the report says so. This never
creates, removes or reclassifies a finding, and never touches the verdict:
it only states what the evidence could not establish.

The run's evidence is the union over both sides, matching how ``evidence_tiers``
is reported, so an atom counts as present when either side carried it. That
makes the list a lower bound: a cause is reported blind only when its
evidence was missing on both sides.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence

from abicheck.model.change import Change
from abicheck.model.change_catalog.assembled import REGISTRY
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.change_catalog.observability import EvidenceConfig, EvidenceSource
from abicheck.model.knowledge.rules import KnowledgePack, Rule
from abicheck.policy.knowledge_causes import probable_causes
from abicheck.policy.knowledge_predictions import (
    UNKNOWN_TOOLCHAIN,
    Toolchain,
    applies,
    predictions,
)

#: ``evidence_tiers`` entries -> evidence atoms (``dwarf_advanced`` implies ``dwarf``).
_TIER_ATOMS: Mapping[str, EvidenceSource] = {
    "elf": EvidenceSource.B,
    "pe": EvidenceSource.B,
    "macho": EvidenceSource.B,
    "dwarf": EvidenceSource.D,
    "dwarf_advanced": EvidenceSource.D,
    "header": EvidenceSource.H,
}
#: Optional ``layer_coverage`` rows -> evidence atoms, when collected at all.
_LAYER_ATOMS: Mapping[str, EvidenceSource] = {
    "L3_build": EvidenceSource.BD,
    "L4_source_abi": EvidenceSource.S,
    "L5_source_graph": EvidenceSource.G,
}
_PLATFORM_TIERS = frozenset({"elf", "pe", "macho"})


def run_evidence(
    evidence_tiers: Iterable[str], layer_coverage: Iterable[Mapping[str, object]]
) -> EvidenceConfig:
    """The evidence atoms this comparison carried on at least one side."""
    atoms = {_TIER_ATOMS[t] for t in evidence_tiers if t in _TIER_ATOMS}
    for row in layer_coverage:
        atom = _LAYER_ATOMS.get(str(row.get("layer", "")))
        if atom is not None and row.get("status") in {"present", "partial"}:
            atoms.add(atom)
    return frozenset(atoms)


def run_platforms(evidence_tiers: Iterable[str]) -> frozenset[str]:
    """Binary formats seen; empty when the run compared header-only surfaces."""
    return frozenset(t for t in evidence_tiers if t in _PLATFORM_TIERS)


def _spell(cfg: EvidenceConfig) -> str:
    return "{" + ",".join(sorted(s.value for s in cfg)) + "}"


def _findings_observable(rule: Rule, evidence: EvidenceConfig) -> bool:
    """True when the run observes every kind a cause rule explains: only the
    attribution is missing then, not a finding, so it is no blind spot."""
    for name in rule.predicts:
        meta = REGISTRY.get(ChangeKind[name])
        declared = meta.observable_at if meta is not None else None
        if not isinstance(declared, tuple) or not any(
            o.observes(evidence) for o in declared
        ):
            return False
    return True


def blind_spots(
    pack: KnowledgePack, evidence: EvidenceConfig, platforms: frozenset[str]
) -> list[dict[str, object]]:
    """One entry per applicable rule whose every configuration needs absent evidence.

    ``missing`` names the atoms of the configuration closest to what the run
    had, so a reader learns the smallest addition that would observe the cause.
    """
    out: list[dict[str, object]] = []
    for rule in pack.rules:
        # A surface rule feeds only the single-version hazard lint (ADR-098 D3);
        # its cause is the flag a flag_delta rule already covers.
        if rule.trigger_form == "surface" or not applies(rule, platforms):
            continue
        if any(cfg <= evidence for cfg in rule.observable_at):
            continue
        if rule.trigger_form == "finding_signature" and _findings_observable(
            rule, evidence
        ):
            continue
        closest = min(rule.observable_at, key=lambda c: (len(c - evidence), _spell(c)))
        entry: dict[str, object] = {
            "rule": rule.id,
            "predicts": list(rule.predicts),
            "observable_at": [_spell(c) for c in rule.observable_at],
            "missing": sorted(s.value for s in closest - evidence),
        }
        if arch := rule.conditions.get("arch"):
            entry["arch"] = list(arch)
        out.append(entry)
    return out


def knowledge_section(
    pack: KnowledgePack,
    evidence_tiers: Sequence[str],
    layer_coverage: Sequence[Mapping[str, object]],
    recorded: Iterable[Change] = (),
    toolchain: Toolchain = UNKNOWN_TOOLCHAIN,
) -> dict[str, object] | None:
    """The report's ``knowledge`` object, or ``None`` when there is nothing to say.

    *recorded* is every change the comparison recorded, whatever its
    disposition, so a suppressed build-flag finding still triggers its
    prediction. A run with no binary on either side is an API-level
    comparison: binary causes are outside its scope, not blind spots of it,
    so it gets no section.
    """
    evidence = run_evidence(evidence_tiers, layer_coverage)
    if EvidenceSource.B not in evidence:
        return None
    platforms = run_platforms(evidence_tiers)
    spots = blind_spots(pack, evidence, platforms)
    changes = list(recorded)
    predicted = predictions(pack, changes, evidence, platforms, toolchain)
    causes = probable_causes(pack, changes, platforms, evidence, toolchain)
    if not spots and not predicted and not causes:
        return None
    return {
        "pack_digest": pack.pack_digest,
        "evidence": sorted(s.value for s in evidence),
        "blind_spots": spots,
        "predictions": predicted,
        "probable_causes": causes,
    }
