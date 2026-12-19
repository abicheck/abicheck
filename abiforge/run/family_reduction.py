# SPDX-License-Identifier: Apache-2.0
"""Build a preselected Linux L2 schedule or replay every width to test transfer."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import subprocess
import tempfile
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any

from abiforge.model.calibration import Source
from abiforge.model.family_reduction import Variant, schedule


def _fingerprint() -> str:
    """Bind line numbers to the product tree, independently of the checkout path."""
    package = Path(__file__).resolve().parents[2] / "abicheck"
    digest = hashlib.sha256()
    for path in sorted(package.rglob("*.py")):
        digest.update(path.relative_to(package).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _measure(
    root: Path,
    backend: str,
    variant: Variant,
    baselines: dict[Source, tuple[Path, dict[str, Any]]],
) -> dict[str, Any]:
    from abiforge.model.calibration_evidence import PROFILES
    from abiforge.model.config import HEADERS_STRIPPED
    from abiforge.run.calibration_cxx import template_variant
    from abiforge.run.calibration_nested import nested_variant
    from abiforge.run.calibration_score import score
    from abiforge.run.calibration_selection import rejected_answers
    from abiforge.run.linux_calibration import _build, _scan

    if variant.family == "nested":
        pair = nested_variant(variant.width, variant.count)
    else:
        pair = template_variant(
            variant.width, variant.count, static=variant.family == "template_static"
        )
    directory = root / variant.family / str(variant.count) / str(variant.width)
    directory.mkdir(parents=True)
    # Key by the entire frozen source, including language. The cache lives
    # for this one compiler/profile only. Each comparison still gets fresh
    # snapshots and reruns its own independent witness.
    if pair.old not in baselines:
        baseline = directory / "1"
        baselines[pair.old] = baseline, _build(baseline, pair.old)
    old, old_build = baselines[pair.old]
    new = directory / "2"
    builds = {"old": old_build, "new": _build(new, pair.new)}
    witness = pair.witness(old, new)
    result = _scan(old, new, backend, PROFILES["L2"], pair.old.is_cxx)
    scored = score(pair.claims, HEADERS_STRIPPED, result, witness)
    # Keep every attributed field and duplicate. Only order is immaterial.
    findings = sorted(
        (asdict(f) for f in result.findings),
        key=lambda row: json.dumps(row, sort_keys=True),
    )
    return {
        **asdict(variant),
        "builds": builds,
        "witness": witness,
        "accepted": scored.accepted,
        "observation": {
            "verdict": result.verdict,
            "decision": scored.decision,
            "findings": findings,
            "kinds": sorted(result.kinds),
            "disclosed": sorted(result.disclosed),
            "unresolved_exports": result.unresolved_exports,
            "claims": [
                {
                    "entity": c.entity.label,
                    "kinds": sorted(c.kinds),
                    "required": c.required,
                    "attribution": status,
                }
                for c, status in zip(pair.claims, scored.attribution, strict=True)
            ],
            "rejected": sorted(rejected_answers(pair, HEADERS_STRIPPED)),
        },
    }


def campaign(mode: str, backend: str) -> dict[str, Any]:
    """Plan without importing the checker. Neither build mode reads prior reports."""
    domain = schedule()
    selected = [v for v in domain if v.selected]
    plan = {
        "mode": mode,
        "domain_size": len(domain),
        "representatives": len(selected),
        "backend": backend,
        "evidence": ["B", "H"],
    }
    if mode == "plan":
        return {**plan, "rows": [asdict(v) for v in domain]}
    if mode not in {"full", "reduced"}:
        raise ValueError("unknown family reduction mode")
    variants = selected if mode == "reduced" else domain
    from abiforge.checkers.calibration_lines import trace_checker

    target = subprocess.check_output(["gcc", "-dumpmachine"], text=True).strip()
    if (
        platform.system() != "Linux"
        or not target.startswith("x86_64-")
        or "linux" not in target
        or target != subprocess.check_output(["g++", "-dumpmachine"], text=True).strip()
    ):
        raise RuntimeError("requires matching Linux x86-64 GCC and G++")
    with tempfile.TemporaryDirectory() as tmp, trace_checker() as lines:
        baselines: dict[Source, tuple[Path, dict[str, Any]]] = {}
        rows = [_measure(Path(tmp), backend, v, baselines) for v in variants]
    return {
        **plan,
        "target": target,
        "provider_builds": len(baselines) + len(variants),
        "gcc": subprocess.check_output(["gcc", "-dumpfullversion"], text=True).strip(),
        "gxx": subprocess.check_output(["g++", "-dumpfullversion"], text=True).strip(),
        "python": platform.python_version(),
        "checker_sha256": _fingerprint(),
        "checker_lines": {
            file: sorted(touched) for file, touched in sorted(lines.items())
        },
        "decisions": dict(Counter(row["observation"]["decision"] for row in rows)),
        "failed": [
            [r["family"], r["count"], r["width"]] for r in rows if not r["accepted"]
        ],
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--mode", choices=("plan", "reduced", "full"), required=True)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    report = campaign(args.mode, args.backend)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {k: v for k, v in report.items() if k not in {"rows", "checker_lines"}}
        )
    )
    return int(
        bool(report.get("failed"))
        or (args.mode != "plan" and not report["checker_lines"])
    )


if __name__ == "__main__":
    raise SystemExit(main())
