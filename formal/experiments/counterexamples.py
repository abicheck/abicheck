# SPDX-License-Identifier: Apache-2.0
"""Search saved E10 observations and emit minimum standalone regression cases."""

from __future__ import annotations

import argparse
import json
import subprocess
from collections import Counter
from pathlib import Path
from typing import Any

from formal.experiments import (
    layout_fragment as layout,
    offset_campaign as campaign,
    offset_insert_client as client,
)

Data = dict[str, Any]
RULE = "type_field_offset_changed"


def diagnose(
    row: Data, cls: Data, probes: Data, reads: Data, changes: list[Data], target: str
) -> str | None:
    i = row["id"]
    try:
        pair = campaign.layouts(row, probes)
    except (KeyError, TypeError, IndexError, ValueError):
        return "layout-evidence"
    if reads["old"] != [i, 1]:
        return "baseline-client"
    if reads["new"] != [i, int(row["pos"] != 0)]:
        return "provider-client"
    expected = Counter(
        f.split(":")[1] for f in cls["findings"] if f.startswith(RULE + ":")
    )
    actual = Counter(c.get("field_name") for c in changes if c.get("kind") == RULE)
    if None in actual:
        return "missing-identity"
    if actual - expected and expected - actual:
        return "wrong-member"
    if expected - actual:
        return "missing-offset"
    if actual - expected:
        return (
            "duplicate-offset"
            if any(n > 1 for n in actual.values())
            else "spurious-offset"
        )
    try:
        campaign.verify_case(row, cls, pair, changes, target, "both")
    except (ValueError, KeyError, TypeError) as exc:
        return "report-" + str(exc)
    return None


def cost(row: Data) -> tuple[int, int, int]:
    return len(row["base"]), sum(row["base"]) + row["ins"], row["id"]


def search(folder: Path, out: Path, cc: str) -> dict[str, int]:
    if cc not in {"gcc", "clang"}:
        raise ValueError("unsupported compiler")
    export = layout.load_export()
    rows = export["rows"]
    profile = campaign.read(folder / "profile.json")
    campaign.require(
        profile["cc"] == cc
        and profile["target"].startswith("x86_64-")
        and "linux" in profile["target"],
        "compiler mismatch",
    )
    probes = campaign.read(folder / "layout.json")
    reads = campaign.read(folder / "clients.json")
    findings = campaign.read(folder / f"compare_{cc}.json")["changes"]
    groups: dict[str, list[Data]] = {}
    for change in findings:
        groups.setdefault(change["symbol"].split("::")[0], []).append(change)
    ids = {str(r["id"]) for r in rows}
    campaign.require(groups.keys() <= {"s" + i for i in ids}, "foreign subject")
    for side in ("old", "new"):
        campaign.require(
            len(reads[side]) == len(rows) and set(probes[side]) == ids,
            "incomplete domain",
        )
    counts: Counter[str] = Counter()
    minima: dict[str, Data] = {}
    for row in rows:
        i = row["id"]
        changes = groups.get(f"s{i}", [])
        observed = {s: reads[s][i] for s in ("old", "new")}
        cls = export["classes"][row["class"]]
        failure = diagnose(row, cls, probes, observed, changes, profile["target"])
        if failure is None:
            continue
        counts[failure] += 1
        if failure not in minima or cost(row) < cost(minima[failure]["row"]):
            minima[failure] = dict(
                failure=failure,
                row=row,
                expected=cls,
                profile=profile,
                measurements={s: probes[s][str(i)] for s in ("old", "new")},
                reads=observed,
                changes=changes,
            )
    out.mkdir(parents=True)
    campaign.save(out / "summary.json", dict(total=len(rows), failures=counts))
    # Never embed input report text in paths or executable source.
    for number, case in enumerate(minima.values()):
        case_dir = out / f"case_{number}"
        case_dir.mkdir()
        campaign.save(case_dir / "witness.json", case)
        i = case["row"]["id"]
        layout._write_sources(case_dir, [dict(case["row"], id=0)])
        (case_dir / "consumer.c").write_text(client.source(1), encoding="utf-8")
        (case_dir / f"test_e10_{i}.py").write_text(
            "from formal.experiments.counterexamples import reproduce\n\n"
            f"def test_e10_{i}(tmp_path):\n"
            f"    assert reproduce({i},tmp_path,{cc!r}) is None\n",
            encoding="utf-8",
        )
    return dict(counts)


def reproduce(index: int, out: Path, cc: str) -> str | None:
    """Rebuild a single known model row. Never execute evidence from disk."""
    if cc not in {"gcc", "clang"}:
        raise ValueError("unsupported compiler")
    export = layout.load_export()
    row = dict(export["rows"][index], id=0)
    layout._write_sources(out, [row])
    probes = json.loads(json.dumps(layout._build(out, cc)))
    reads = client.observe(out, cc, 1)
    _, groups = layout._compare(out, cc)
    campaign.require(set(groups) <= {"s0"}, "foreign subject")
    target = subprocess.check_output([cc, "-dumpmachine"], text=True).strip()
    return diagnose(
        row,
        export["classes"][row["class"]],
        probes,
        {s: v[0] for s, v in reads.items()},
        groups.get("s0", []),
        target,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    result = search(args.evidence, args.output, args.cc)
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(int(bool(result)))
