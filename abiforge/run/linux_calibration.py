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
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from abiforge.checkers.abicheck import (
    CHECKER,
    excluded_release_headers,
    snapshot,
    try_profile_snapshot,
    verify_release_evidence,
)
from abiforge.checkers.protocol import Judgement
from abiforge.model.calibration import Pair, Source
from abiforge.model.calibration_evidence import PROFILES, EvidenceProfile, ScanStatus
from abiforge.run.calibration_c import record_pair, symbol_pair
from abiforge.run.calibration_cxx import template_pair, virtual_pair
from abiforge.run.calibration_nested import callback_pair, nested_pair
from abiforge.run.calibration_python import python_pair
from abiforge.run.calibration_score import Score, metrics, score
from abiforge.run.calibration_selection import (
    L2_FAULTS,
    polarity,
    rejected_answers,
    selection,
)
from abiforge.run.calibration_transport import convention_pair, enum_pair

_FLAGS = ("-O2", "-g0", "-s", "-shared", "-fPIC")


def pilots() -> dict[str, Pair]:
    families: dict[str, Callable[[bool], Pair]] = {
        "record": record_pair,
        "nested": nested_pair,
        "callback": callback_pair,
        "template": template_pair,
        "virtual": virtual_pair,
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


def _build(
    directory: Path,
    source: Source,
    *,
    extra_flags: tuple[str, ...] = (),
    compiler: str | None = None,
) -> dict[str, Any]:
    directory.mkdir()
    header = directory / "api.h"
    header.write_text(source.header, encoding="utf-8")
    default_compiler, standard, filename = (
        ("g++", "c++17", "pilot.cpp") if source.is_cxx else ("gcc", "c17", "pilot.c")
    )
    compiler = compiler or default_compiler
    (directory / filename).write_text(source.implementation, encoding="utf-8")
    so = directory / "libpilot.so"
    flags = (f"-std={standard}", *_FLAGS, *extra_flags)
    subprocess.run(
        [compiler, *flags, filename, "-o", so.name],
        cwd=directory,
        check=True,
        timeout=30,
    )
    table = subprocess.check_output(["readelf", "-SW", so], text=True, timeout=30)
    return {
        "compiler": compiler,
        "flags": flags,
        "sections": release_sections(table),
        "elf_sha256": hashlib.sha256(so.read_bytes()).hexdigest(),
        "header_sha256": hashlib.sha256(header.read_bytes()).hexdigest(),
    }


def _scan(
    old: Path, new: Path, backend: str, profile: EvidenceProfile, is_cxx: bool
) -> Judgement:
    if profile.effective is None:
        raise ValueError("incomplete scan cannot be compared")

    def side(directory: Path, with_headers: bool) -> Any:
        headers = [directory / "api.h"] if with_headers else []
        snap = snapshot(
            directory / "libpilot.so",
            headers,
            version=directory.name,
            is_cxx=is_cxx,
            compiler="g++" if is_cxx else "gcc",
            backend=backend,
            gcc_options=None,
            public_dump=True,
        )
        verify_release_evidence(snap, backend if headers else None)
        return snap

    return CHECKER.judge(side(old, "H" in profile.old), side(new, "H" in profile.new))


def _degraded_controls(old: Path, new: Path, backend: str) -> list[dict[str, object]]:
    """An intentionally invalid header must be rejected or explicitly excluded."""
    controls: list[dict[str, object]] = []
    for side, directory in (("old", old), ("new", new)):
        bad = directory / "degraded.h"
        bad.write_text("#error unusable_public_header\n", encoding="utf-8")
        for headers in ([bad], [directory / "api.h", bad]):
            snap, error = try_profile_snapshot(
                directory / "libpilot.so",
                headers,
                version=directory.name,
                is_cxx=False,
                compiler="gcc",
                backend=backend,
                gcc_options=None,
                public_dump=True,
            )
            status: ScanStatus
            if (
                snap is None
                and error
                and bad.name in error
                and "unusable_public_header" in error
            ):
                status = "failed"
            elif snap is not None and {
                Path(h).name for h in excluded_release_headers(snap)
            } == {bad.name}:
                status = "partial"
            else:
                raise ValueError(
                    f"unexpected {side} header result: {error or 'no exclusion'}"
                )
            base = PROFILES["L2"]
            incomplete = (
                replace(base, old_status=status)
                if side == "old"
                else replace(base, new_status=status)
            )
            if incomplete.effective is not None:
                raise ValueError("incomplete evidence was scored")
            controls.append(
                {
                    "side": side,
                    "headers": [h.name for h in headers],
                    "profile": incomplete.receipt(),
                    "decision": "unknown",
                }
            )
    return controls


def campaign(root: Path, backend: str, *, l2_smoke: bool = False) -> dict[str, Any]:
    cases = pilots()
    plan = selection(cases)
    profiles = PROFILES
    faults = L2_FAULTS
    if l2_smoke:
        cases = {name: cases[name] for name in plan["selected"]}
        profiles = {"L2": PROFILES["L2"]}
    else:
        faults = faults | {"missing_means_removed"}
    target = subprocess.check_output(["gcc", "-dumpmachine"], text=True).strip()
    if (
        platform.system() != "Linux"
        or not target.startswith("x86_64")
        or "linux" not in target
    ):
        raise RuntimeError(f"expected Linux x86-64, got {target}")
    if (
        not l2_smoke
        and subprocess.check_output(["g++", "-dumpmachine"], text=True).strip()
        != target
    ):
        raise RuntimeError("C and C++ targets differ")
    controls: list[dict[str, object]] = []
    rows: list[dict[str, Any]] = []
    scores: dict[str, list[Score]] = defaultdict(list)
    detected: dict[str, list[str]] = {fault: [] for fault in sorted(faults)}
    for name, pair in cases.items():
        if pair.old.is_cxx != pair.new.is_cxx:
            raise ValueError(f"language changed in {name}")
        directory = root / name
        directory.mkdir(parents=True)
        old, new = directory / "1", directory / "2"
        builds = {"old": _build(old, pair.old), "new": _build(new, pair.new)}
        witness = pair.witness(old, new)
        for level, profile in profiles.items():
            evidence = profile.effective
            if evidence is None:
                raise ValueError(f"incomplete input for {level}/{name}")
            result = _scan(old, new, backend, profile, pair.old.is_cxx)
            actual = score(pair.claims, evidence, result, witness)
            scores[level].append(actual)
            for fault in rejected_answers(pair, evidence):
                detected[fault].append(f"{level}/{name}")
            rows.append(
                {
                    "case": name,
                    "builds": builds,
                    "level": level,
                    "profile": profile.receipt(),
                    "polarity": polarity(pair),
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
        if not l2_smoke and name == "record/control":
            controls = _degraded_controls(old, new, backend)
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
    if not l2_smoke:
        checks["degraded_inputs"] = len(controls) == 4
        checks["asymmetric_controls"] = all(
            f"{level}/mixed" in detected["missing_means_removed"]
            for level in ("L2-L0", "L0-L2")
        )
    return {
        "mode": "l2-smoke" if l2_smoke else "full",
        "selection": plan,
        "degraded_controls": controls,
        "target": target,
        "backend": backend,
        "gcc": subprocess.check_output(["gcc", "-dumpfullversion"], text=True).strip(),
        "g++": None
        if l2_smoke
        else subprocess.check_output(["g++", "-dumpfullversion"], text=True).strip(),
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
    parser.add_argument(
        "--l2-smoke",
        action="store_true",
        help="build only the three L2 evaluator controls certified in Lean",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = campaign(Path(tmp), args.backend, l2_smoke=args.l2_smoke)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
    return int(not all(report["checks"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
