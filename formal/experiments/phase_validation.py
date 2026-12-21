# SPDX-License-Identifier: Apache-2.0
"""Locate the first lost public offset or pointer-depth observation.

For bounded, unambiguous public C declarations with default gating. Run
against both snapshots plus independently measured old and new values.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from abicheck.detector_registry import registry
from abicheck.model import AbiSnapshot
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.policy.gate_contribution import gate_contribution_for_change
from abicheck.report.diff_report import to_json
from abicheck.serialization import load_snapshot, snapshot_from_dict, snapshot_to_dict
from abicheck.workflows.compare_policy import compare_snapshots

OFFSET = ChangeKind.TYPE_FIELD_OFFSET_CHANGED.value
DEPTH = ChangeKind.PARAM_POINTER_LEVEL_CHANGED.value


@dataclass(frozen=True)
class Fact:
    symbol: str
    slot: str | int
    old: int
    new: int

    @property
    def kind(self) -> str:
        return OFFSET if isinstance(self.slot, str) else DEPTH

    def __post_init__(self) -> None:
        if (
            not isinstance(self.symbol, str)
            or not self.symbol
            or self.old == self.new
            or any(type(x) is not int or x < 0 for x in (self.old, self.new))
        ):
            raise ValueError("expected a directed nonnegative change")
        if not (
            (type(self.slot) is int and self.slot >= 0)
            or (isinstance(self.slot, str) and self.slot)
        ):
            raise ValueError("missing slot")


def _observe(snapshot: AbiSnapshot, fact: Fact) -> tuple[Any, int | None]:
    if isinstance(fact.slot, str):
        rows = [
            (record.entity_id, field.offset_bits)
            for record in snapshot.declarations.types
            if record.name == fact.symbol
            for field in record.fields
            if field.name == fact.slot
        ]
    else:
        rows = [
            (fn.entity_id, fn.params[fact.slot].pointer_depth)
            for fn in snapshot.declarations.functions
            if fn.mangled == fact.symbol and len(fn.params) > fact.slot
        ]
    if len(rows) != 1:
        raise ValueError("missing or ambiguous entity")
    return rows[0]


def _check(stage: str, facts: tuple[Fact, ...], actual: list[dict[str, Any]]) -> None:
    for fact in facts:
        key = "field_name" if fact.kind == OFFSET else "parameter_index"
        found = [
            r
            for r in actual
            if r.get("kind") == fact.kind
            and r.get("symbol") == fact.symbol
            and type(r.get(key)) is type(fact.slot)
            and r[key] == fact.slot
        ]
        if len(found) != 1 or (
            found[0].get("old_value"),
            found[0].get("new_value"),
        ) != (str(fact.old), str(fact.new)):
            raise ValueError(f"{stage}: {fact}")
        if stage != "detect" and found[0].get("compatibility_decision") != "BREAKING":
            raise ValueError(f"{stage}: disposition for {fact}")


def _typed(changes: list[Any]) -> list[dict[str, Any]]:
    return [
        dict(
            kind=c.kind.value,
            symbol=c.symbol,
            field_name=c.field_name,
            parameter_index=c.parameter_index,
            old_value=c.old_value,
            new_value=c.new_value,
            entity_id=c.entity_id,
            compatibility_decision=c.compatibility_decision.value
            if c.compatibility_decision
            else None,
        )
        for c in changes
        if c.kind.value in (OFFSET, DEPTH)
    ]


def audit(
    old: AbiSnapshot, new: AbiSnapshot, facts: tuple[Fact, ...]
) -> dict[str, int]:
    """Require an exact inventory of both selected kinds for these public snapshots."""
    if not facts or len(set(facts)) != len(facts):
        raise ValueError("empty or duplicate observation")
    copies = []
    for side, snapshot in (("old", old), ("new", new)):
        restored = snapshot_from_dict(snapshot_to_dict(snapshot))
        for fact in facts:
            try:
                original = _observe(snapshot, fact)
                if original[1] != getattr(fact, side):
                    raise ValueError("value mismatch")
            except ValueError as exc:
                raise ValueError(f"extraction: {side} {fact}") from exc
            try:
                if _observe(restored, fact) != original:
                    raise ValueError("value or identity mismatch")
            except ValueError as exc:
                raise ValueError(f"snapshot round trip: {side} {fact}") from exc
        copies.append(restored)
    registry.ensure_loaded()
    raw = _typed(registry.run_all(*copies)[0])
    _check("detect", facts, raw)
    if len(raw) != len(facts):
        raise ValueError("detect: unexpected finding")
    result = compare_snapshots(*copies)
    dispositions = Counter(
        (r.kind, r.symbol, r.disposition.value)
        for r in result.disposition_ledger
        if r.kind in (OFFSET, DEPTH)
    )
    if dispositions != Counter((f.kind, f.symbol, "gating") for f in facts):
        raise ValueError("policy: ledger mismatch")
    classified = _typed(result.changes)
    _check("policy", facts, classified)

    def identity(r):
        return (
            r["kind"],
            r["symbol"],
            r["parameter_index"],
            r["field_name"],
            r["entity_id"],
        )

    if Counter(map(identity, raw)) != Counter(map(identity, classified)):
        raise ValueError("policy: identity mismatch")
    # Capture the default policy result before rendering can mutate or lose it.
    gates = {
        (
            c.kind.value,
            c.symbol,
            c.field_name if c.kind.value == OFFSET else c.parameter_index,
        ): gate_contribution_for_change(c, None)
        for c in result.changes
        if c.kind.value in (OFFSET, DEPTH)
    }
    reported = [
        c
        for c in json.loads(to_json(result))["changes"]
        if c["kind"] in (OFFSET, DEPTH)
    ]
    _check("report", facts, reported)
    if len(reported) != len(raw):
        raise ValueError("report: unexpected finding")
    for row in reported:
        slot = "field_name" if row["kind"] == OFFSET else "parameter_index"
        key = (row["kind"], row["symbol"], row[slot])
        value = row.get("gate_contribution")
        if type(value) is not int or value != gates[key] or value <= 0:
            raise ValueError(f"report: gate contribution for {key}")
    return {
        "observations": len(facts),
        "detected": len(raw),
        "gating": len(classified),
        "reported": len(reported),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("facts", type=Path)
    args = parser.parse_args(argv)
    try:
        rows = json.loads(args.facts.read_bytes())
        if not isinstance(rows, list):
            raise ValueError("expected a list of observations")
        facts = tuple(Fact(**row) for row in rows)
        counts = audit(load_snapshot(args.old), load_snapshot(args.new), facts)
    except (ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(counts, sort_keys=True))


if __name__ == "__main__":
    main()
