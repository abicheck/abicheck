# SPDX-License-Identifier: Apache-2.0
"""Validate native Windows compiler receipts and merge them into the wheel ledger."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
from pathlib import Path

from windows_replay_scope import LEDGER, scopes

_ENTRY_STATUSES = {"compared", "captured_old", "captured_new"}
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def _replay_entries(row: dict, replay: dict, scope: str, result: dict) -> dict:
    expected_scope = scopes(row)[scope]
    expected = set(expected_scope["blocked_entries"]) | set(
        expected_scope["covered_entries"]
    )
    selection = set(result.get("selection", expected))
    entries = result["entries"]
    pending = set(result["pending"])
    if (
        not entries.keys() <= selection <= expected
        or pending != selection - entries.keys()
    ):
        raise ValueError(f"Receipt entries disagree with {row['old']} {scope}")
    if result["required"] != len(selection) or set(entries.values()) - _ENTRY_STATUSES:
        raise ValueError(f"Invalid AST coverage for {row['old']} {scope}")
    if pending != result["diagnostics"].keys():
        raise ValueError(f"Missing diagnostics for {row['old']} {scope}")
    receipts = result["receipts"]
    if not receipts or any(not _SHA256.fullmatch(item["sha256"]) for item in receipts):
        raise ValueError(f"Missing CLI receipts for {row['old']} {scope}")
    if not replay["toolchain"].get("VCToolsVersion") or not replay["toolchain"].get(
        "WindowsSDKVersion"
    ):
        raise ValueError(f"Missing Windows toolchain identity for {row['old']} {scope}")
    return {
        "status": "partial" if expected - entries.keys() else "complete",
        "entries": entries,
        "pending": sorted(expected - entries.keys()),
        "required": len(expected),
        "covered": len(entries),
    }


def _diagnosed_blockers(row: dict, coverages: dict, replays: dict) -> dict:
    """Account for the old NumPy configuration header missing from its wheel."""
    if row["project"] != "intel-numpy":
        return {}
    result = {}
    for scope, coverage in coverages.items():
        missing = replays[scope]["diagnostics"]
        if not missing or set(missing) != set(coverage["pending"]):
            return {}
        for sides in missing.values():
            if "numpyconfig.h' file not found" not in sides.get("old", ""):
                return {}
            if sides.get("new") not in {"compiled", "entry_absent"}:
                return {}
        original = scopes(row)[scope]
        result[scope] = {
            "target": "x86_64-pc-windows-msvc",
            "standard": original["standard"],
            "dependency": "Generated numpyconfig.h absent from the Intel NumPy 1.14.3 wheel",
            "blocked_entries": missing,
            "covered_entries": sorted(coverage["entries"]),
            "non_cxx_include_entries": original.get("non_cxx_include_entries", []),
        }
    return result


def apply(row: dict, receipts: list[tuple[str, dict]]) -> None:
    if not row.get("windows_replay_baseline"):
        row["windows_replay_baseline"] = row["target_constraint_blockers"]
    coverages = row.setdefault("changed_header_constraint_coverage", {})
    native = row.setdefault("windows_native_replay", {})
    for source, replay in receipts:
        if row["wheel_sha256"] != replay["wheel_sha256"]:
            raise ValueError(f"Wheel SHA-256 mismatch for {row['old']}")
        for scope, result in replay["scopes"].items():
            if (
                result.get("selection") == []
                and not result["entries"]
                and not result["pending"]
            ):
                continue
            coverage = _replay_entries(row, replay, scope, result)
            previous = native.get(scope)
            combined = {}
            if previous and previous["evidence_sha256"] == source:
                continue
            if (
                "selection" in result
                and len(result["selection"]) < coverage["required"]
            ):
                if not previous:
                    raise ValueError(
                        f"Retry has no earlier scope for {row['old']} {scope}"
                    )
                combined = coverages[scope]["entries"] | coverage["entries"]
                missing = set(coverage["pending"]) - combined.keys()
                coverage.update(
                    entries=combined,
                    pending=sorted(missing),
                    covered=len(combined),
                    status="partial" if missing else "complete",
                )
            if scope in native and not set(coverages[scope]["entries"]) <= set(
                coverage["entries"]
            ):
                continue
            coverages[scope] = coverage
            native[scope] = {
                "evidence_sha256": source,
                **{k: replay[k] for k in ("toolchain", "dependency_wheels")},
                **{k: result[k] for k in ("findings", "diagnostics", "receipts")},
            }
            if replay.get("support_headers"):
                native[scope]["support_headers"] = replay["support_headers"]
            if result.get("ast_diagnostics"):
                native[scope]["ast_diagnostics"] = result["ast_diagnostics"]
            if "workflow_job" in replay:
                native[scope]["workflow_job"] = replay["workflow_job"]
            if combined:
                native[scope]["previous_receipts"] = previous
    if scopes(row).keys() <= native.keys():
        row.pop("target_constraint_blockers", None)
        if any(item["pending"] for item in coverages.values()):
            if blockers := _diagnosed_blockers(row, coverages, native):
                row["target_constraint_blockers"] = blockers


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger", type=Path, default=LEDGER)
    parser.add_argument(
        "--workflow-job", help="GitHub Actions job that produced the artifact"
    )
    parser.add_argument("receipts", nargs="+", type=Path)
    args = parser.parse_args()
    if args.workflow_job and len(args.receipts) != 1:
        parser.error("--workflow-job requires one receipt artifact")
    with gzip.open(args.ledger, "rt", encoding="utf-8") as stream:
        rows = [json.loads(line) for line in stream]
    pairs = {(row["old"], row["new"]): row for row in rows}
    by_pair: dict[tuple[str, str], list[tuple[str, dict]]] = {}
    for path in args.receipts:
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        for replay in json.loads(data):
            if args.workflow_job:
                replay["workflow_job"] = args.workflow_job
            by_pair.setdefault((replay["old"], replay["new"]), []).append(
                (digest, replay)
            )
    for pair, receipts in by_pair.items():
        apply(pairs[pair], receipts)
    raw = "".join(
        json.dumps(row, separators=(",", ":")) + "\n" for row in rows
    ).encode()
    temporary = args.ledger.with_suffix(".tmp")
    with (
        temporary.open("wb") as stream,
        gzip.GzipFile(fileobj=stream, mode="wb", filename="", mtime=0) as compressed,
    ):
        compressed.write(raw)
    temporary.replace(args.ledger)
    print(f"Updated {len(by_pair)} wheel pairs")


if __name__ == "__main__":
    main()
