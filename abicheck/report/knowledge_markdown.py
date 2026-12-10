# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Markdown section: witnessed causes this run's evidence cannot observe
(the report's ``knowledge`` object, schema 7.13).

Formats already-structured values and decides nothing: which causes are
blind is :mod:`abicheck.policy.knowledge_blind_spots`'s decision.
"""

from __future__ import annotations

from collections.abc import Mapping

__all__ = ["render_knowledge_section"]

_ATOM_NAMES: Mapping[str, str] = {
    "B": "binary",
    "D": "debug info",
    "H": "public headers",
    "BD": "build data",
    "S": "sources",
    "G": "source graph",
}


def render_knowledge_section(data: object) -> list[str]:
    """The ``## Blind spots`` section, or nothing without blind spots."""
    if not isinstance(data, Mapping):
        return []
    spots = [s for s in data.get("blind_spots") or [] if isinstance(s, Mapping)]
    if not spots:
        return []
    lines = [
        "## Blind spots",
        "",
        "Compatibility causes witnessed by real compiler runs that this "
        "comparison's evidence cannot observe. They are not findings, and they "
        "do not change the verdict: a clean result says nothing about them.",
        "",
        "| Cause | Would show as | Add to observe |",
        "|---|---|---|",
    ]
    for s in spots:
        add = " + ".join(_ATOM_NAMES.get(str(a), str(a)) for a in s["missing"])
        arch = s.get("arch")
        cause = f"`{s['rule']}`" + (f" ({', '.join(arch)} only)" if arch else "")
        kinds = ", ".join(f"`{k}`" for k in s["predicts"])
        lines.append(f"| {cause} | {kinds} | {add} |")
    lines.append("")
    return lines
