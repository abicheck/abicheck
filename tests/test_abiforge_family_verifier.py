# SPDX-License-Identifier: Apache-2.0
"""Exercise the standalone reduction verifier without ABIForge or a compiler."""

from __future__ import annotations

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest

VERIFY = (
    Path(__file__).resolve().parents[1]
    / "research/standard-space/compatibility-basis/verify_families.py"
)
# First width for each successive stride. Fixed examples deliberately use
# thresholds rather than the verifier's layout or the runner's expressions.
CLASSES = {
    "nested": {1: 8, 4: 12, 8: 16},
    "template": {1: 8, 5: 12, 9: 16},
    "template_static": {1: 4},
}
Report = dict[str, Any]


def _case(family: str, count: int, width: int) -> Report:
    rep = max(start for start in CLASSES[family] if start <= width)
    stride = CLASSES[family][rep]
    c = family == "nested"
    baseline = 8 if c else 4
    broken = stride > baseline
    offset = count * stride
    size = 4 + offset
    findings: list[Report] = []
    if broken:
        findings = [
            dict(
                symbol="Leaf" if c else "Packet",
                kind="TYPE_FIELD_OFFSET_CHANGED",
                field_name="value" if c else "tail",
                old_value=str(32 if c else 32 * count),
                new_value=str(8 * (stride - 4 if c else offset)),
                impact="BREAKING",
            ),
            dict(
                symbol="Packet",
                kind="TYPE_SIZE_CHANGED",
                field_name=None,
                old_value=str(8 * (4 + count * baseline)),
                new_value=str(8 * size),
                impact="BREAKING",
            ),
        ]
        claims = [
            {
                "entity": f["symbol"],
                "required": True,
                "kinds": [f["kind"]],
                "attribution": "matched",
            }
            for f in findings
        ]
    else:
        protected = ("Leaf", "Packet") if c else ("Packet", "Box", "Box<int>")
        claims = [
            {"entity": symbol, "required": False, "kinds": [], "attribution": "matched"}
            for symbol in protected
        ]
    build = {
        "compiler": "gcc" if c else "g++",
        "flags": [
            "-std=c17" if c else "-std=c++17",
            "-O2",
            "-g0",
            "-s",
            "-shared",
            "-fPIC",
        ],
        "sections": [".text", ".dynsym"],
        "elf_sha256": "a" * 64,
        "header_sha256": f"{100 + count + 10 * int(c):064x}",
    }
    return {
        "family": family,
        "count": count,
        "width": width,
        "representative": rep,
        "stride": stride,
        "size": size,
        "offset": offset,
        "witness": "compiled",
        "accepted": True,
        "builds": {"old": build, "new": {**build, "header_sha256": f"{width:064x}"}},
        "observation": {
            "findings": findings,
            "kinds": sorted({f["kind"] for f in findings}),
            "disclosed": [],
            "unresolved_exports": None,
            "claims": claims,
            "verdict": "BREAKING" if broken else "NO_CHANGE",
            "decision": "TP" if broken else "TN",
            "rejected": ["always_compatible", "always_unknown", "wrong_entity"]
            if broken
            else ["always_breaking", "always_unknown"],
        },
    }


@pytest.fixture
def reports() -> tuple[Report, Report]:
    full: Report = {
        "mode": "full",
        "failed": [],
        "representatives": 14,
        "domain_size": 66,
        "provider_builds": 70,
        "backend": "castxml",
        "target": "x86_64-linux-gnu",
        "evidence": ["B", "H"],
        "gcc": "14.2",
        "gxx": "14.2",
        "python": "3.14",
        "checker_sha256": "1" * 64,
        "checker_lines": {"abicheck/compare/sample.py": [3, 4, 19]},
        "rows": [_case(f, n, w) for f in CLASSES for n in (2, 5) for w in range(1, 12)],
    }
    kept = deepcopy(full)
    kept["mode"] = "reduced"
    kept["provider_builds"] = 18
    kept["rows"] = [
        r for r in reversed(kept["rows"]) if r["width"] == r["representative"]
    ]
    return full, kept


def _run(
    directory: Path, full: Report, kept: Report
) -> subprocess.CompletedProcess[str]:
    files = [directory / name for name in ("full.json", "reduced.json")]
    for path, data in zip(files, (full, kept)):
        path.write_text(json.dumps(data), encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-I", "-S", "-O", VERIFY, "--backend", "castxml", *files],
        text=True,
        capture_output=True,
        timeout=30,
        cwd=directory,
    )


def test_isolated_verifier_reconstructs_both_domains_out_of_order(
    tmp_path: Path, reports: tuple[Report, Report]
) -> None:
    result = _run(tmp_path, *reports)
    assert result.returncode == 0, result.stderr
    assert "66 variants, 14 distinct layout classes" in result.stdout


@pytest.mark.parametrize(
    "mutation",
    [
        "wrong_builds",
        "duplicate",
        "missing",
        "wrong_rep",
        "wrong_offset",
        "wrong_mode",
        "wrong_backend",
        "no_headers",
        "debug",
        "wrong_checker",
        "no_trace",
        "line_loss",
        "claim",
        "fault",
        "same_input",
        "extra_finding",
        "different_replay",
        "different_input",
        "empty_witness",
    ],
)
def test_verifier_rejects_wrong_replay(
    tmp_path: Path, reports: tuple[Report, Report], mutation: str
) -> None:
    full, kept = reports
    variant = full["rows"][4]  # width 5, represented by 4
    observation = variant["observation"]
    if mutation == "wrong_builds":
        kept["provider_builds"] = 14
    elif mutation == "duplicate":
        full["rows"][0] = full["rows"][1]
    elif mutation == "missing":
        kept["rows"].pop()
    elif mutation == "wrong_rep":
        variant["representative"] = 5
    elif mutation == "wrong_offset":
        variant["offset"] += 4
    elif mutation == "wrong_mode":
        kept["mode"] = "full"
    elif mutation == "wrong_backend":
        full["backend"] = "clang"
    elif mutation == "no_headers":
        kept["evidence"] = ["B"]
    elif mutation == "debug":
        variant["builds"]["new"]["sections"].append(".zdebug_info")
    elif mutation == "wrong_checker":
        kept["checker_sha256"] = "b" * 64
    elif mutation == "no_trace":
        full["checker_lines"] = {}
    elif mutation == "line_loss":
        kept["checker_lines"]["abicheck/compare/sample.py"] = [3, 4, 20]
    elif mutation == "claim":
        observation["claims"].pop()
    elif mutation == "fault":
        observation["rejected"].pop()
    elif mutation == "same_input":
        variant["builds"]["new"]["header_sha256"] = full["rows"][3]["builds"]["new"][
            "header_sha256"
        ]
    elif mutation == "extra_finding":
        observation["findings"].append(dict(observation["findings"][0]))
    elif mutation == "different_replay":
        kept["rows"][0]["observation"]["verdict"] = "COMPATIBLE"
    elif mutation == "different_input":
        kept["rows"][0]["builds"]["old"]["header_sha256"] = "f" * 64
    elif mutation == "empty_witness":
        variant["witness"] = ""
    result = _run(tmp_path, full, kept)
    assert result.returncode == 2, result.stderr


def test_common_wrong_layout_value_fails_even_if_replays_agree(
    tmp_path: Path, reports: tuple[Report, Report]
) -> None:
    for report in reports:
        for row in report["rows"]:
            if row["family"] == "template":
                row["observation"]["findings"][0]["new_value"] = "0"
    result = _run(tmp_path, *reports)
    assert result.returncode == 2 and "misattributed" in result.stderr
