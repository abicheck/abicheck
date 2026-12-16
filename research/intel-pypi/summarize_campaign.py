# SPDX-License-Identifier: Apache-2.0
"""Count verified static_assert/requires scopes in the Intel wheel ledger."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any


def has_complete_ast_scope(row: dict) -> bool:
    scopes = row.get("changed_header_constraint_coverage", {})
    phases = {"host", "device"}
    if (
        scopes
        and (not phases.intersection(scopes) or phases <= scopes.keys())
        and all(
            scope["status"] == "complete" and scope["covered"] == scope["required"]
            for scope in scopes.values()
        )
    ):
        return True
    scopes = row.get("verified_constraint_scope", {})
    return bool(scopes) and all(
        scope["status"] == "complete_for_changed_headers" for scope in scopes.values()
    )


def has_complete_external_blocker_scope(row: dict) -> bool:
    scopes = row.get("target_constraint_blockers", {})
    phases = {"host", "device"}
    if not scopes or (phases.intersection(scopes) and not phases <= scopes.keys()):
        return False
    for scope in scopes.values():
        blocked = set(scope["blocked_entries"])
        covered = set(scope["covered_entries"])
        inventory_only = set(scope.get("non_cxx_include_entries", []))
        if (
            not blocked
            or blocked & covered
            or inventory_only & (blocked | covered)
            or len(blocked | covered | inventory_only) != row["changed_header_count"]
        ):
            return False
    return True


def has_complete_reconstructed_layout(row: dict) -> bool:
    scopes = row.get("verified_reconstructed_include_layout", {})
    if set(scopes) != {"c11", "c++20"}:
        return False
    return all(
        scope["status"] == "complete"
        and scope["covered"] == scope["required"] == row["changed_header_count"]
        and scope["receipt_sha256"]
        for scope in scopes.values()
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument(
        "--expected-pairs",
        type=int,
        help="Require this many distinct wheel pairs in the ledger",
    )
    parser.add_argument(
        "--require-accounted",
        action="store_true",
        help="Fail if the ledger is empty or a wheel pair still lacks a result",
    )
    args = parser.parse_args()
    counts: Counter[str] = Counter()
    seen: set[tuple[str, str]] = set()
    pending: list[dict[str, Any]] = []
    with args.ledger.open(encoding="utf-8") as stream:
        for line in stream:
            row = json.loads(line)
            pair = row["old"], row["new"]
            if pair in seen:
                parser.error(f"duplicate wheel pair: {pair}")
            seen.add(pair)
            for name, scope in row.get(
                "changed_header_constraint_coverage", {}
            ).items():
                entries = set(scope["entries"])
                missing = set(scope.get("pending", []))
                if (
                    scope["covered"] != len(entries)
                    or entries & missing
                    or (
                        "pending" in scope
                        and scope["required"] != len(entries) + len(missing)
                    )
                ):
                    parser.error(f"inconsistent AST coverage for {pair} in {name}")
            status = row["inventory_status"]
            if status in {"no_headers", "same_header_crc"}:
                counts[status] += 1
                continue
            if status not in {"candidate_changes", "no_lexical_candidates"}:
                counts["inventory_pending"] += 1
                pending.append({key: row[key] for key in ("project", "old", "new")})
                continue
            counts["changed_headers"] += 1
            replay = row.get("verified_fixed_install_preprocessing", {})
            if has_complete_ast_scope(row):
                counts["complete_ast_scope"] += 1
            elif replay.get("status") == "complete" and replay.get(
                "replay_receipt_sha256"
            ):
                counts["equivalent_preprocessed_input"] += 1
            elif has_complete_reconstructed_layout(row):
                counts["complete_reconstructed_include_layout"] += 1
            else:
                counts["without_complete_ast_or_equivalence"] += 1
                if has_complete_external_blocker_scope(row):
                    counts["with_complete_external_blocker_scope"] += 1
                else:
                    pending.append(
                        {
                            **{key: row[key] for key in ("project", "old", "new")},
                            "scopes": {
                                name: {
                                    key: scope[key]
                                    for key in (
                                        "status",
                                        "covered",
                                        "required",
                                        "pending",
                                    )
                                    if key in scope
                                }
                                for name, scope in row.get(
                                    "changed_header_constraint_coverage", {}
                                ).items()
                            },
                        }
                    )
    print(
        json.dumps(
            {"total": len(seen), **counts, "pending_pairs": pending},
            indent=2,
            sort_keys=True,
        )
    )
    if args.expected_pairs is not None and len(seen) != args.expected_pairs:
        parser.error(f"expected {args.expected_pairs} wheel pairs, found {len(seen)}")
    return int(args.require_accounted and (not seen or bool(pending)))


if __name__ == "__main__":
    raise SystemExit(main())
