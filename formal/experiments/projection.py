# SPDX-License-Identifier: Apache-2.0
"""Independent, bounded projection of typed findings from Lean input tables.

Only the Python standard library and checked-in tables are trusted here.
The caller authenticates the record and establishes the target profile.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

OFFSET = "type_field_offset_changed"
DEPTH = "param_pointer_level_changed"
TABLES = {"E10": "fragment", "E16": "record_edit_fragment", "E13": "func_fragment"}


@lru_cache
def _rows(fragment: str) -> list[list[Any]]:
    path = Path(__file__).parents[1] / "lean" / (TABLES[fragment] + "_cases.json")
    return json.loads(path.read_bytes())["rows"]


def _depths(row: list[Any]) -> dict[int, tuple[str, str]]:
    old, operation, position, spelling = row[:4]
    new = old.copy()
    if operation == "rem":
        del new[position]
    elif operation == "ins":
        new.insert(position, spelling)
    elif operation == "set":
        new[position] = spelling
    else:
        raise ValueError("unknown parameter edit")
    # An insertion shifts later slots. Compare the types seen in each slot.
    return {
        i: (str(a.count("*")), str(b.count("*")))
        for i, (a, b) in enumerate(zip(old, new, strict=False))
        if a.count("*") != b.count("*")
    }


def _offsets(
    fragment: str, row: list[Any], probe: dict[str, Any]
) -> dict[str, tuple[str, str]]:
    base, edit = row[:2]
    old, new = row[-3:-1]
    if json.dumps([probe["old"], probe["new"]]) != json.dumps([old, new]):
        raise ValueError("layout differs from table")
    # Track old field identities through insertion, removal, swap or retype.
    order = list(range(len(base)))
    if fragment == "E10":
        order.insert(edit, -1)
    else:
        operation, i, j = edit
        if operation == 0:
            del order[i]
        elif operation == 1:
            order[i], order[j] = order[j], order[i]
        elif operation != 2:
            raise ValueError("unknown record edit")
    return {
        f"f{i}": (str(old[0][i] * 8), str(offset * 8))
        for i, offset in zip(order, new[0], strict=True)
        if i >= 0 and old[0][i] != offset
    }


def verify(record: dict[str, Any]) -> None:
    """Reject missing, extra, reversed, duplicate or reassigned rule instances."""
    fragment, number, lane = record["id"].split("/")
    rows = _rows(fragment)
    index = int(number)
    if not 0 <= index < len(rows) or number != str(index):
        raise ValueError("case index")
    if lane not in (("hdr", "dwarf", "both") if fragment == "E16" else ("both",)):
        raise ValueError("unsupported lane")
    evidence = record["evidence"]
    row = rows[index]
    expected: dict[Any, tuple[str, str]]
    if fragment == "E13":
        kind, slot, symbol = DEPTH, "parameter_index", "f" + number
        expected = _depths(row)
        # A signature edit that keeps the SysV call is a source break
        # (ADR-094 D8). Lean's call bit decides it, not the report.
        breaking = not row[4]
    else:
        breaking = True
        kind, slot, symbol = OFFSET, "field_name", "s" + number
        expected = _offsets(fragment, row, evidence["probe"])
    severity = "breaking" if breaking else "api_break"
    for finding in evidence["report"]:
        if finding["kind"] != kind:
            continue
        key = finding.get(slot)
        if (
            type(key) is not (int if kind == DEPTH else str)
            or finding.get("symbol") != symbol
            or finding.get("severity") != severity
            or finding.get("compatibility_decision") != severity.upper()
            or expected.pop(key, None)
            != (finding.get("old_value"), finding.get("new_value"))
        ):
            raise ValueError(f"invalid {kind} projection for {record['id']}")
    if expected:
        raise ValueError(f"missing {kind} projection for {record['id']}")
