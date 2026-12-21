# SPDX-License-Identifier: Apache-2.0
"""Executable source contracts. Preservation here means unchanged role text only."""

from __future__ import annotations

from dataclasses import dataclass, replace
from types import MappingProxyType

from abiforge.model.config import Config
from abiforge.model.opkit import EditOp
from abiforge.model.seeds import Seed
from abiforge.model.space import seed_flags_conflict


@dataclass(frozen=True)
class EditContract:
    operator: str
    configuration: str
    required: tuple[str, ...]
    allowed: tuple[str, ...]
    changed: tuple[str, ...]
    preserved: tuple[str, ...]
    rebuilt: bool
    evidence_changed: bool
    violations: tuple[str, ...]


def _step(op: EditOp, seed: Seed, config: Config) -> tuple[Seed, Config, EditContract]:
    if not op.applies_to(seed) or seed.lang != config.lang:
        raise ValueError("missing roles or language mismatch")
    reason = op.requires(config) or seed_flags_conflict(seed, config.flags, op)
    if reason:
        raise ValueError(reason)
    before = dict(seed.roles)
    patch = op.edit(MappingProxyType(before))
    changed = {k for k, v in patch.items() if before.get(k) != v}
    allowed = set(op.roles)
    flags = op.new_flags(config.flags)
    new_config = op.new_side_config(config)
    evidence = new_config.evidence
    rebuilt = flags != config.flags
    problems = []
    if not patch.keys() <= allowed:
        problems.append("undeclared role write")
    if not rebuilt and not set(op.touches) <= changed:
        problems.append("declared touch missing")
    if not changed and not rebuilt and evidence == config.evidence:
        problems.append("no effective edit")
    contract = EditContract(
        op.name,
        config.id,
        op.roles,
        tuple(sorted(allowed)),
        tuple(sorted(changed)),
        tuple(sorted(before.keys() - changed)),
        rebuilt,
        evidence != config.evidence,
        tuple(problems),
    )
    return (
        replace(seed, roles=before | patch),
        replace(new_config, flags=flags),
        contract,
    )


def check_edit(op: EditOp, seed: Seed, config: Config) -> EditContract:
    return _step(op, seed, config)[2]


@dataclass(frozen=True)
class Composition:
    seed: Seed
    config: Config
    steps: tuple[EditContract, ...]
    overwritten: tuple[str, ...]
    cancelled: tuple[str, ...]


def compose_edits(seed: Seed, config: Config, *ops: EditOp) -> Composition:
    """Run in order. Never union verdicts or assume disjoint roles imply ABI independence."""
    current = seed
    active = config
    steps = []
    written: set[str] = set()
    overwritten: set[str] = set()
    for op in ops:
        current, active, step = _step(op, current, active)
        if step.violations:
            raise ValueError(f"{op.name}: {step.violations}")
        touched = set(step.changed)
        if step.rebuilt:
            touched.add("@flags")
        if step.evidence_changed:
            touched.add("@evidence")
        overwritten.update(touched & written)
        written.update(touched)
        steps.append(step)
    initial = {**seed.roles, "@flags": config.flags, "@evidence": config.evidence}
    final = {**current.roles, "@flags": active.flags, "@evidence": active.evidence}
    return Composition(
        current,
        active,
        tuple(steps),
        tuple(sorted(overwritten)),
        tuple(sorted(k for k in overwritten if initial[k] == final[k])),
    )
