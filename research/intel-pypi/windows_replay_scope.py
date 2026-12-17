# SPDX-License-Identifier: Apache-2.0
"""The Windows replay scopes shared by the runner and the ledger validator."""

from pathlib import Path

LEDGER = Path(__file__).resolve().with_name("constraint-campaign.jsonl.gz")


def scopes(row: dict) -> dict:
    targets = row.get("windows_replay_baseline") or row["target_constraint_blockers"]
    if row["project"] != "daal-include":
        return targets
    oneapi = {
        entry: info
        for section in ("blocked_entries", "covered_entries")
        for entry, info in (
            targets["cpu/c++20"][section].items()
            if isinstance(targets["cpu/c++20"][section], dict)
            else dict.fromkeys(targets["cpu/c++20"][section]).items()
        )
        if "/include/oneapi/" in entry
    }
    return targets | {
        lane: {"standard": "c++20", "blocked_entries": oneapi, "covered_entries": []}
        for lane in ("host", "device")
    }
