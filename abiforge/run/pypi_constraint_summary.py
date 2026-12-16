# SPDX-License-Identifier: Apache-2.0
"""Combine PyPI constraint receipts for a specified target and frontend."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .pypi_constraint_coverage import constraint_coverage
from .pypi_constraint_plan import cxx_constraint_entries

COMPLETE_SUMMARY_STATUSES = frozenset(
    {
        "complete",
        "header_metadata_equal",
        "no_header_members",
        "no_cxx_entries",
    }
)


@dataclass(frozen=True)
class Scope:
    platform: str
    frontend: str
    target: str
    language: str
    standard: str

    def accepts(self, argv: list[str]) -> bool:
        targets = [
            arg.partition("=")[2] if arg.startswith("--target=") else argv[index + 1]
            for index, arg in enumerate(argv[:-1])
            if arg.startswith("--target=") or arg in ("-target", "--target")
        ]
        languages = [argv[i + 1] for i, arg in enumerate(argv[:-1]) if arg == "-x"]
        standards = [arg[5:] for arg in argv if arg.startswith("-std=")]
        host_only = "--offload-host-only" in argv
        device_only = "-fsycl-device-only" in argv or "--offload-device-only" in argv
        phase_matches = {
            "cpu": "-fsycl" not in argv and not (host_only or device_only),
            "host": "-fsycl" in argv and host_only and not device_only,
            "device": "-fsycl" in argv and device_only and not host_only,
        }
        return (
            phase_matches[self.frontend]
            and (targets or ["default"])[-1] == self.target
            and (languages or [None])[-1] == self.language
            and (standards or [None])[-1] == self.standard
        )


def _wheel_pair(row: dict[str, Any]) -> tuple[str, ...]:
    return (
        row["project"],
        row["old"]["filename"],
        row["old"]["sha256"],
        row["new"]["filename"],
        row["new"]["sha256"],
    )


def _matches_platform(row: dict[str, Any], scope: Scope) -> bool:
    return any(tag.rsplit("-", 1)[-1] == scope.platform for tag in row["tags"])


def _ast_failures(row: dict[str, Any]) -> dict[str, dict[str, Any]]:
    comparison = row.get("constraint_comparison", {})
    paired = comparison.get("batches", [comparison])
    captures = row.get("one_sided_constraint_capture", {})
    failures = {}
    for batch in (*paired, *captures.get("old", []), *captures.get("new", [])):
        if batch.get("status") in (None, "reported", "captured"):
            continue
        details = {
            "status": batch["status"],
            "dropped_headers": batch.get("dropped_headers"),
        }
        steps = batch.get("dumps", {})
        if "dump" in batch:
            steps = {"capture": batch["dump"]}
        details["steps"] = {
            side: {
                key: step.get(key)
                for key in ("exit", "timed_out", "stderr_tail", "argv")
            }
            for side, step in steps.items()
        }
        failures.update(dict.fromkeys(batch.get("entries", []), details))
    return failures


def summarize(
    plan: Path,
    receipts: list[Path],
    scope: Scope,
    projects: set[str],
) -> Iterator[dict[str, Any]]:
    """Report AST evidence by pinned wheel pair and changed header path."""
    evidence: dict[tuple[str, ...], dict[str, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    attempted: dict[tuple[str, ...], dict[str, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for path in receipts:
        with path.open("rb") as stream:
            for line in stream:
                row = json.loads(line)
                if row.get("probe_frontend") != scope.frontend or not _matches_platform(
                    row, scope
                ):
                    continue
                pair = _wheel_pair(row)
                reference = {
                    "receipt": str(path),
                    "receipt_line_sha256": hashlib.sha256(line).hexdigest(),
                    "compiler": row.get("probe_compiler", {}).get("version"),
                }
                covered = constraint_coverage(row, "explicit")["entries"]
                failures = _ast_failures(row)
                for entry, sides in row["probes"].items():
                    commands = [
                        result["argv"] for result in sides.values() if "argv" in result
                    ]
                    if not commands or not all(
                        scope.accepts(argv) for argv in commands
                    ):
                        continue
                    if status := covered.get(entry):
                        evidence[pair][entry].append({**reference, "status": status})
                    else:
                        attempted[pair][entry].append(
                            {
                                **reference,
                                "ast": failures.get(entry),
                                "probes": {
                                    side: {
                                        "status": result["status"],
                                        "diagnostic": result.get(
                                            "primary_diagnostic", result.get("error")
                                        ),
                                    }
                                    for side, result in sides.items()
                                },
                            }
                        )
    with plan.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            if (projects and row["project"] not in projects) or not _matches_platform(
                row, scope
            ):
                continue
            pair = _wheel_pair(row)
            members, inventory_only = cxx_constraint_entries(
                row.get("changed_headers", [])
            )
            expected = set(members)
            completed = expected & evidence[pair].keys()
            pending = expected - completed
            if not expected:
                status = "no_cxx_entries" if inventory_only else row["status"]
            elif not pending:
                status = "complete"
            elif completed:
                status = "partial"
            else:
                status = "no_ast_evidence"
            yield {
                **{key: row[key] for key in ("project", "old", "new", "tags")},
                "scope": asdict(scope),
                "status": status,
                "required": len(expected),
                "covered": len(completed),
                "non_cxx_include_entries": inventory_only,
                "entries": {
                    entry: evidence[pair][entry] for entry in sorted(completed)
                },
                "pending": {
                    entry: attempted[pair].get(entry, []) for entry in sorted(pending)
                },
            }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--receipt", type=Path, action="append", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--project", action="append", default=[])
    parser.add_argument("--platform", required=True)
    parser.add_argument("--frontend", choices=("cpu", "host", "device"), required=True)
    parser.add_argument(
        "--target", required=True, help="Clang target triple or 'default'"
    )
    parser.add_argument("--language", choices=("c", "c++"), default="c++")
    parser.add_argument("--standard", default="c++20")
    parser.add_argument("--require-complete", action="store_true")
    args = parser.parse_args()
    if any(args.out.resolve() == path.resolve() for path in (args.plan, *args.receipt)):
        parser.error("--out must differ from the plan and receipt paths")
    scope = Scope(
        args.platform, args.frontend, args.target, args.language, args.standard
    )
    counts: Counter[str] = Counter()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as output:
        for row in summarize(args.plan, args.receipt, scope, set(args.project)):
            counts[row["status"]] += 1
            print(json.dumps(row, sort_keys=True), file=output)
    print(json.dumps(counts, sort_keys=True))
    return int(
        args.require_complete
        and (not counts or bool(counts.keys() - COMPLETE_SUMMARY_STATUSES))
    )


if __name__ == "__main__":
    raise SystemExit(main())
