"""Edition-specific replay evidence for the Annex A inventory."""

from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

Evidence = dict[str, dict[str, list[dict[str, Any]]]]


def _certificate(root: Path, item: dict[str, Any]) -> dict[str, Any]:
    path, _, theorem = item["proof"].partition("#")
    if not theorem or not (root / path).is_file():
        raise ValueError(f"Unknown schedule proof: {item['proof']}")
    if not 0 < item["minimum"] <= item["reference"]:
        raise ValueError(f"Invalid schedule size: {item['proof']}")
    declaration = re.compile(
        r"^\s*(?:private\s+)?theorem\s+" + re.escape(theorem) + r"\b"
    )
    with (root / path).open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if declaration.search(line):
                return {**item, "proof": f"{path}#L{line_number}", "theorem": theorem}
    raise ValueError(f"Missing theorem: {item['proof']}")


def read_evidence(directory: Path, editions: set[str]) -> Evidence:
    """Join checked-in paired receipts and individually indexed replay groups."""
    evidence: Evidence = {edition: defaultdict(list) for edition in editions}
    root = directory.parents[2]
    paired = directory / "paired-client-results.csv"
    paired_source = paired.relative_to(root).as_posix()
    with paired.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        for row in reader:
            edition, head = row["standard"], row["production"]
            if edition not in evidence or not (
                head and row["edit"] and row["l2"] and row["with_probes"]
            ):
                raise ValueError(
                    f"{paired.name}:{reader.line_num}: incomplete replay evidence"
                )
            evidence[edition][head].append(
                {"source": f"{paired_source}#L{reader.line_num}", "edit": row["edit"]}
            )

    manifest = json.loads(
        (directory / "grammar-evidence.json").read_text(encoding="utf-8")
    )
    schedules = {
        key: [_certificate(root, item) for item in items]
        for key, items in manifest["schedules"].items()
    }
    for group in manifest["replays"]:
        edition = group["edition"]
        source = group["runner"]
        heads = group["heads"]
        if (
            edition not in evidence
            or not heads
            or len(set(heads)) != len(heads)
            or not group["profiles"]
        ):
            raise ValueError(f"{source}: invalid heading group at {edition}")
        if not (root / source).is_file():
            raise ValueError(f"Unknown replay runner: {source}")
        entry = {
            "source": source,
            "arguments": group["arguments"],
            "profiles": group["profiles"],
        }
        if "schedule" in group:
            entry["certificates"] = schedules[group["schedule"]]
        for head in heads:
            evidence[edition][head].append(entry)
    return evidence


def describe_evidence(
    edition: str,
    heads: set[str],
    registered: set[str],
    evidence: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """Report independent registration, observed replay and scoped reduction."""
    verified = set(evidence)
    if unexpected := verified - registered:
        raise ValueError(
            f"{edition}: evidence for unregistered heads {sorted(unexpected)}"
        )
    certificates = {
        head: [proof for entry in entries for proof in entry.get("certificates", ())]
        for head, entries in evidence.items()
    }
    certified = {head for head, proofs in certificates.items() if proofs}
    reduced = {
        head
        for head, proofs in certificates.items()
        if any(proof["minimum"] < proof["reference"] for proof in proofs)
    }
    return {
        "registered_heads": sorted(registered),
        "verified": len(verified),
        "verified_heads": sorted(verified),
        "reduced": len(reduced),
        "reduced_heads": sorted(reduced),
        "certified_heads": sorted(certified),
        "open": {
            "registration": sorted(heads - registered),
            "verification": sorted(heads - verified),
            "without_schedule_certificate": sorted(heads - certified),
        },
        "evidence": {head: evidence[head] for head in sorted(evidence)},
    }
