# SPDX-License-Identifier: Apache-2.0
"""Directional compatibility of explicit, independent scalar and buffer clauses."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _valid(key: str, value: Any) -> bool:
    if key in {"input_range", "result_range"}:
        return (
            isinstance(value, list)
            and len(value) == 2
            and all(type(n) is int for n in value)
            and value[0] <= value[1]
        )
    if key in {"nonnull", "returns_nonnull"}:
        return type(value) is bool
    if key == "ownership":
        return value in ("borrow", "consume")
    if key == "alignment":
        return type(value) is int and value > 0 and value & (value - 1) == 0
    if key == "min_bytes":
        return type(value) is int and value >= 0
    return False


def _violation(key: str, old: Any, new: Any) -> dict | None:
    if key in ("input_range", "result_range"):
        # Clients may pass any old input. Implementations may return any new result.
        inner, outer = (old, new) if key == "input_range" else (new, old)
        for bound in inner:
            if not outer[0] <= bound <= outer[1]:
                return {"value": bound}
    elif key == "ownership" and old != new:
        return {"from": old, "to": new}
    elif key in ("min_bytes", "alignment") and new > old:
        return {"value": old}
    elif (key == "nonnull" and new and not old) or (
        key == "returns_nonnull" and old and not new
    ):
        return {"value": None}
    return None


def compare(old: dict, new: dict) -> dict:
    if not isinstance(old, dict) or not isinstance(new, dict):
        raise ValueError("expected two contract objects")
    if any(type(d.get("schema")) is not int or d["schema"] != 1 for d in (old, new)):
        raise ValueError("unsupported contract schema")
    if (
        not isinstance(old.get("symbol"), str)
        or not old["symbol"]
        or old["symbol"] != new.get("symbol")
    ):
        raise ValueError("contract subject mismatch")
    if any(
        set(d) != {"schema", "symbol", "clauses"} or not isinstance(d["clauses"], dict)
        for d in (old, new)
    ):
        raise ValueError("invalid contract envelope")
    left, right = old["clauses"], new["clauses"]
    failed = {}
    checked = []
    unknown = []
    for key in sorted(left.keys() | right.keys()):
        if not _valid(key, left.get(key)) or not _valid(key, right.get(key)):
            unknown.append(key)
            continue
        case = _violation(key, left[key], right[key])
        if case is not None:
            failed[key] = case
        else:
            checked.append(key)
    status = (
        "incompatible"
        if failed
        else "unknown"
        if unknown or not checked
        else "preserved"
    )
    return dict(
        schema=1,
        symbol=old["symbol"],
        status=status,
        preserved=checked,
        unknown=unknown,
        counterexamples=failed,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    args = parser.parse_args()
    answer = compare(
        json.loads(args.old.read_bytes()), json.loads(args.new.read_bytes())
    )
    print(json.dumps(answer, indent=2))
    raise SystemExit(
        {"preserved": 0, "incompatible": 1, "unknown": 2}[answer["status"]]
    )
