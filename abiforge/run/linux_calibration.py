# SPDX-License-Identifier: Apache-2.0
"""Calibrate Linux x86-64 binary replacement with stripped providers and headers."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import subprocess
import tempfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck import CHECKER, snapshot, verify_release_evidence
from abiforge.checkers.protocol import Judgement
from abiforge.model.calibration import Pair, Source
from abiforge.model.config import BINARY, HEADERS_STRIPPED, EvidenceSet
from abiforge.run.calibration_c import record_pair, symbol_pair
from abiforge.run.calibration_python import python_pair
from abiforge.run.calibration_score import Score, metrics, score, seeded_answers
from abiforge.run.calibration_transport import convention_pair, enum_pair

_FLAGS = ("-std=c17", "-O2", "-g0", "-s", "-shared", "-fPIC")
_PROFILES = {"L2": HEADERS_STRIPPED, "L0": BINARY}
_FAULTS = {
    "always_breaking",
    "always_compatible",
    "always_unknown",
    "all_records_public",
    "ignore_pointer_records",
    "wrong_entity",
    "missing_means_removed",
}


def pilots() -> dict[str, Pair]:
    families: dict[str, Callable[[bool], Pair]] = {
        "record": record_pair,
        "symbol": symbol_pair,
        "convention": convention_pair,
        "enum": enum_pair,
        "python": python_pair,
    }
    cases = {
        f"{family}/{label}": generate(broken)
        for family, generate in families.items()
        for label, broken in (("break", True), ("control", False))
    }
    cases["mixed"] = record_pair(False, mixed=True)
    return cases


def release_sections(table: str) -> list[str]:
    sections = re.findall(r"\[\s*\d+\]\s+(\.\S+)", table)
    if ".dynsym" not in sections or any(
        s.startswith((".debug", ".zdebug", ".gnu_debug", ".symtab")) for s in sections
    ):
        raise ValueError(f"expected a stripped ELF provider, got {sections}")
    return sections


def _build(directory: Path, source: Source) -> dict[str, Any]:
    directory.mkdir()
    header = directory / "api.h"
    header.write_text(source.header, encoding="utf-8")
    (directory / "pilot.c").write_text(source.implementation, encoding="utf-8")
    so = directory / "libpilot.so"
    flags = _FLAGS
    subprocess.run(
        ["gcc", *flags, "pilot.c", "-o", so.name], cwd=directory, check=True, timeout=30
    )
    table = subprocess.check_output(["readelf", "-SW", so], text=True, timeout=30)
    return {
        "flags": flags,
        "sections": release_sections(table),
        "elf_sha256": hashlib.sha256(so.read_bytes()).hexdigest(),
        "header_sha256": hashlib.sha256(header.read_bytes()).hexdigest(),
    }


def _scan(old: Path, new: Path, backend: str, evidence: EvidenceSet) -> Judgement:
    def side(directory: Path) -> Any:
        headers = [directory / "api.h"] if "H" in evidence else []
        snap = snapshot(
            directory / "libpilot.so",
            headers,
            version=directory.name,
            is_cxx=False,
            compiler="gcc",
            backend=backend,
            gcc_options=None,
            public_dump=True,
        )
        verify_release_evidence(snap, backend if headers else None)
        return snap

    return CHECKER.judge(side(old), side(new))


def campaign(root: Path, backend: str) -> dict[str, Any]:
    target = subprocess.check_output(["gcc", "-dumpmachine"], text=True).strip()
    if (
        platform.system() != "Linux"
        or not target.startswith("x86_64")
        or "linux" not in target
    ):
        raise RuntimeError(f"expected Linux x86-64, got {target}")
    cases = pilots()
    rows: list[dict[str, Any]] = []
    scores: dict[str, list[Score]] = defaultdict(list)
    detected: dict[str, list[str]] = {fault: [] for fault in sorted(_FAULTS)}
    for name, pair in cases.items():
        directory = root / name
        directory.mkdir(parents=True)
        old, new = directory / "1", directory / "2"
        builds = {"old": _build(old, pair.old), "new": _build(new, pair.new)}
        witness = pair.witness(old, new)
        for level, evidence in _PROFILES.items():
            result = _scan(old, new, backend, evidence)
            actual = score(pair.claims, evidence, result, witness)
            scores[level].append(actual)
            for fault, answer in seeded_answers(pair.claims, evidence).items():
                if not score(pair.claims, evidence, answer, witness).accepted:
                    if fault == "reference":
                        raise ValueError(
                            f"compliant control rejected on {level}/{name}"
                        )
                    detected[fault].append(f"{level}/{name}")
            rows.append(
                {
                    "case": name,
                    "builds": builds,
                    "level": level,
                    "evidence": sorted(evidence.atoms),
                    "verdict": result.verdict,
                    "findings": [asdict(f) for f in result.findings],
                    "decision": actual.decision,
                    "truth": "break" if actual.broken else "control",
                    "accepted": actual.accepted,
                    "claims": [
                        {
                            "required": c.required,
                            "needs": sorted(c.needs),
                            "kinds": sorted(c.kinds),
                            "rename_to": c.rename_to,
                            "attribution": status,
                            "assessment": assessment.receipt(),
                        }
                        for c, status, assessment in zip(
                            pair.claims, actual.attribution, actual.assessments
                        )
                    ],
                }
            )
    checks = {
        "replay": bool(rows) and all(row["accepted"] for row in rows),
        "complete_L2": bool(scores["L2"])
        and all(
            s.decision in {"TP", "TN"} and set(s.attribution) == {"matched"}
            for s in scores["L2"]
        ),
        "faults": all(detected.values()),
        "mixed_attribution": "L2/mixed" in detected["all_records_public"],
    }
    return {
        "target": target,
        "backend": backend,
        "gcc": subprocess.check_output(["gcc", "-dumpfullversion"], text=True).strip(),
        "python": platform.python_version(),
        "checks": checks,
        "detected": detected,
        "metrics": {key: metrics(group) for key, group in scores.items()},
        "rows": rows,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = campaign(Path(tmp), args.backend)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
    return int(not all(report["checks"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
