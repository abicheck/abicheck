# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Markdown section: how much of each side's export table the public
contract placed (``DiffResult.export_resolution``, schema 7.12).

Formats already-structured values and decides nothing (the package's
``compute_*``/``render_*`` split): the classification is
``buildsource.export_resolution``'s.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = ["export_resolution_lines", "render_export_resolution_section"]

#: Unresolved groups listed per side; the rest are counted in one line.
MAX_GROUPS = 10


def _pct(part: int, total: int) -> str:
    return f"{part / total:.1%}" if total else "0.0%"


def export_resolution_lines(side: Mapping[str, Any], *, label: str = "") -> list[str]:
    """Plain-text lines for one side's resolution (shared by the Markdown
    section and the ``dump`` summary)."""
    total = int(side["total"])
    unresolved = int(side["unresolved"])
    head = f"{label}: " if label else ""
    lines = [
        f"{head}{total} exports — {side['in_contract']} in contract, "
        f"{side['internal']} internal, {unresolved} unresolved "
        f"({_pct(unresolved, total)})"
    ]
    groups = list(side.get("unresolved_groups") or [])
    for g in groups[:MAX_GROUPS]:
        reasons = ", ".join(f"{k} {v}" for k, v in sorted(g["reasons"].items()))
        lines.append(f"  {g['count']:>5}  {g['owner_kind']} {g['owner']}  ({reasons})")
        lines.append(f"         hint: {g['hint']}")
    if len(groups) > MAX_GROUPS:
        rest = sum(int(g["count"]) for g in groups[MAX_GROUPS:])
        lines.append(f"  … {len(groups) - MAX_GROUPS} more groups ({rest} exports)")
    return lines


def render_export_resolution_section(data: object) -> list[str]:
    """The ``## Export resolution`` section, or nothing when *data* is not a
    resolution mapping or no side has an unresolved export."""
    if not isinstance(data, Mapping):
        return []
    sides = [(k, s) for k in ("old", "new") if isinstance(s := data.get(k), Mapping)]
    if not any(int(s["unresolved"]) for _, s in sides):
        return []
    lines = [
        "## Export resolution",
        "",
        "Exports the parsed public headers do not let the contract place are "
        "*unresolved*: findings on them stay UNKNOWN rather than in or out of "
        "contract.",
        "",
        "```",
    ]
    for k, s in sides:
        lines += export_resolution_lines(s, label=k)
    lines += ["```", ""]
    return lines
