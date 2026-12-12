# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Markdown sections for the report's ``knowledge`` object (schema 7.15):
probable causes of recorded findings, predictions from recorded build-flag
changes, and witnessed causes this run's evidence cannot observe.

Formats already-structured values and decides nothing: causes are
:mod:`abicheck.policy.knowledge_causes`'s decision, outcomes are
:mod:`abicheck.policy.knowledge_predictions`'s and blind spots are
:mod:`abicheck.policy.knowledge_blind_spots`'s.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from abicheck.report.markdown_text import md_text

__all__ = ["render_knowledge_section"]

_ATOM_NAMES: Mapping[str, str] = {
    "B": "binary",
    "D": "debug info",
    "H": "public headers",
    "BD": "build data",
    "S": "sources",
    "G": "source graph",
}


def _atoms(values: Any) -> str:
    return " + ".join(_ATOM_NAMES.get(str(a), str(a)) for a in values or [])


def _cause(entry: Mapping[str, Any]) -> str:
    arch = entry.get("arch")
    cause = f"`{entry['rule']}`" + (f" ({', '.join(arch)} only)" if arch else "")
    return cause + _SCOPE_LABELS.get(str(entry.get("toolchain_scope")), "")


#: ADR-098 D8: say when the run's compiler is not one the rule was witnessed on.
_SCOPE_LABELS = {
    "extrapolated": " (compiler version not witnessed)",
    "unknown": " (build compiler not recorded)",
}


def _outcome(item: Mapping[str, Any]) -> str:
    outcome = item.get("outcome")
    if outcome == "confirmed":
        return "observed"
    if outcome == "not_observed":
        return "not observed: no affected type surfaced"
    return f"cannot be observed here: add {_atoms(item.get('missing'))}"


def _change(c: Mapping[str, Any]) -> str:
    old = md_text(c.get("old") or "not set", table=True)
    new = md_text(c.get("new") or "not set", table=True)
    return f"{md_text(c['option'], code=True, table=True)}: {old} → {new}"


def _render_predictions(data: Mapping[str, Any]) -> list[str]:
    preds = [p for p in data.get("predictions") or [] if isinstance(p, Mapping)]
    if not preds:
        return []
    lines = [
        "## Predictions vs observations",
        "",
        "Build data or the binaries' DWARF producer strings show a flag "
        "change whose effect real compiler runs "
        "witnessed. Each row says what that change should cause and whether "
        "this comparison shows it. These rows are not findings and do not "
        "change the verdict.",
        "",
        "| Cause | Build change | Predicted | Outcome |",
        "|---|---|---|---|",
    ]
    for p in preds:
        changes = "; ".join(_change(c) for c in p["build_changes"])
        for item in p["predicted"]:
            lines.append(
                f"| {_cause(p)} | {changes} | `{item['kind']}` | {_outcome(item)} |"
            )
    lines.append("")
    return lines


def render_knowledge_section(data: object) -> list[str]:
    """The ``## Probable causes``, ``## Predictions vs observations`` and ``## Blind spots`` sections."""
    if not isinstance(data, Mapping):
        return []
    return _render_causes(data) + _render_predictions(data) + _render_blind_spots(data)


_OUTCOME_TEXT = {
    "link_failure": "consumers built against the old release fail to link or load",
    "load_failure": "consumers fail to load",
    "runtime_divergence": "consumers run but disagree with the library at run time",
    "none": "no consumer-visible effect witnessed",
}


def _render_causes(data: Mapping[str, Any]) -> list[str]:
    causes = [c for c in data.get("probable_causes") or [] if isinstance(c, Mapping)]
    if not causes:
        return []
    lines = [
        "## Probable causes",
        "",
        "Recorded findings that match the pattern of a cause witnessed by real "
        "compiler runs. This explains findings; it does not add, remove or "
        "reclassify them, and it does not change the verdict.",
        "",
        "| Cause | Findings explained | Consumer effect | Remedy |",
        "|---|---|---|---|",
    ]
    for c in causes:
        found = c["findings"]
        shown = ", ".join(
            md_text(f["symbol"], code=True, table=True) for f in found[:5]
        ) + (f" and {len(found) - 5} more" if len(found) > 5 else "")
        effect = _OUTCOME_TEXT.get(
            str(c["consumer_outcome"]), str(c["consumer_outcome"])
        )
        remedy = md_text(c.get("remedy") or "", table=True)
        lines.append(f"| {_cause(c)} | {len(found)}: {shown} | {effect} | {remedy} |")
    lines.append("")
    return lines


def _render_blind_spots(data: Mapping[str, Any]) -> list[str]:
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
        kinds = ", ".join(f"`{k}`" for k in s["predicts"])
        lines.append(f"| {_cause(s)} | {kinds} | {_atoms(s['missing'])} |")
    lines.append("")
    return lines
