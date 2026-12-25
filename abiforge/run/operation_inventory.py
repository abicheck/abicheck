# SPDX-License-Identifier: Apache-2.0
"""Index consumer operations and candidate experiments without executing them."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from abiforge.checkers import operation_mapping
from abiforge.model.c_abi_l2_inventory import OBLIGATIONS, SOURCE_REFERENCES
from abiforge.model.linux_coverage_map import MAP_FILE, obligations
from abiforge.model.operation_inventory import OPERATIONS, PROBES, RELATED, STEPS
from abiforge.operators import OP_BY_NAME
from abiforge.run.c_abi_l2_receipts import family_obligations

_ROOT = MAP_FILE.parents[2]
_SPEC = _ROOT / "docs/contribute/plans/abiforge-abi-inventory.md"


def _specification(path: Path) -> dict[str, str]:
    """Read P0's local source anchors and original interaction rationales."""
    anchors: dict[str, str] = {}
    table = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            table = ""
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if cells[0] in {"ID", "From"}:
            table = cells[0]
            continue
        if not table or cells[0].startswith("---"):
            continue
        label = cells[0] if table == "ID" else "×".join(cells[:2])
        if (
            len(cells) != (4 if table == "ID" else 3)
            or not all(cells)
            or label in anchors
        ):
            raise ValueError(f"invalid P0 row: {line}")
        anchors[label] = cells[-1]
    if not anchors or not any("×" in key for key in anchors):
        raise ValueError("missing P0 specification table")
    return anchors


def _validate_links(labels: set[str], families: set[str]) -> None:
    for name, op in OPERATIONS.items():
        for keys, domain in ((op.linux_ids, labels), (op.c_families, families)):
            if len(keys) != len(set(keys)) or not set(keys) <= domain:
                raise ValueError(f"unknown or repeated reference for {name}: {keys}")
        if not op.linux_ids or not op.observation:
            raise ValueError(f"empty operation: {name}")
    stepped = [rule for step in STEPS.values() for rule in step.rules]
    if sorted(stepped) != sorted(label for label in labels if "×" not in label):
        raise ValueError("the consumer steps do not partition the local rules")
    for group, requirement in OBLIGATIONS.items():
        if (
            not requirement.sources
            or set(requirement.sources) - SOURCE_REFERENCES.keys()
        ):
            raise ValueError(f"missing source for C ABI group {group}")


def _linux_index() -> dict[str, Any]:
    rows = obligations()
    anchors = _specification(_SPEC)
    local = {key for key in anchors if "×" not in key}
    if not anchors.keys() <= rows.keys() or not RELATED.keys() <= local:
        raise ValueError("P0, Linux map and related operators disagree")
    for label in rows:
        if not set(label.split("×")) <= local:
            raise ValueError(f"unknown Linux operation in {label}")
    campaigns: dict[str, list[str]] = {key: [] for key in rows}
    for name, (entry, assigned) in PROBES.items():
        argv = entry.split()
        path = (
            (_ROOT / argv[1].replace(".", "/")).with_suffix(".py")
            if argv[0] == "-m"
            else MAP_FILE.parent / argv[0]
        )
        if not path.is_file():
            raise ValueError(f"unknown Linux campaign path: {entry}")
        for label in assigned.split():
            if label not in campaigns or name in campaigns[label]:
                raise ValueError(f"unknown or repeated label {label} for {name}")
            campaigns[label].append(name)
    return {
        key: {
            "observation": operation,
            "control": control,
            "origin": "p0" if key in anchors else "screening",
            "sources": {part: anchors[part] for part in key.split("×")},
            "interaction_reason": anchors.get(key) if "×" in key else None,
            "candidate_campaigns": campaigns[key],
            "related_operator": RELATED.get(key),
        }
        for key, (operation, control) in rows.items()
    }


def inventory() -> dict[str, Any]:
    """Structural links and open work. Receipts are scored by the caller."""
    linux = _linux_index()
    owners = family_obligations()
    _validate_links(set(linux), set(owners))
    assigned = {label for op in OPERATIONS.values() for label in op.linux_ids}
    assigned_c = {family for op in OPERATIONS.values() for family in op.c_families}
    return {
        "scope": "linux-x86_64-sysv",
        "direction": "frozen-client-v1-to-provider-v2",
        "status": "inventory-only",
        "operations": {key: asdict(op) for key, op in OPERATIONS.items()},
        "steps": {key: asdict(step) for key, step in STEPS.items()},
        "linux_obligations": linux,
        "campaigns": {name: entry for name, (entry, _) in PROBES.items()},
        "c_abi_groups": {key: asdict(group) for key, group in OBLIGATIONS.items()},
        "source_references": SOURCE_REFERENCES,
        "open": {
            "unlinked_linux_ids": sorted(linux.keys() - assigned),
            "unlinked_c_families": sorted(owners.keys() - assigned_c),
            "missing_campaigns": sorted(
                key for key, row in linux.items() if not row["candidate_campaigns"]
            ),
            "missing_operators": sorted(
                key
                for key in linux
                if "×" not in key and RELATED.get(key) not in OP_BY_NAME
            ),
        },
        "checker": operation_mapping.mapping(),
    }


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2))
