# SPDX-License-Identifier: Apache-2.0
"""Run and summarize the native ABI checks shared by the function fragments."""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404
import sys
import time
from collections.abc import Callable
from pathlib import Path

_SUBJ = re.compile(r"^f(\d+)$")


def run_command(
    command: list[str], *, check: bool = False
) -> subprocess.CompletedProcess[str]:
    """Run the selected compiler, fixture, or checker with literal arguments."""
    return subprocess.run(command, capture_output=True, text=True, check=check)  # nosec B603


def compare_batch(out: Path, cc: str) -> dict[int, list[dict]]:
    rep = out / f"compare_{cc}.json"
    rep.unlink(missing_ok=True)
    proc = run_command(
        [
            "abicheck",
            "compare",
            str(out / f"libold_{cc}.so"),
            str(out / f"libnew_{cc}.so"),
            "--set",
            "compile.lang=c",
            "--header",
            f"old={out / 'old.h'}",
            "--header",
            f"new={out / 'new.h'}",
            "-o",
            f"json={rep}",
        ]
    )
    if proc.returncode not in (0, 2, 4) or not rep.exists():
        sys.stderr.write(proc.stderr)
        raise SystemExit(f"abicheck compare ({cc}) failed with exit {proc.returncode}")
    by: dict[int, list[dict]] = {}
    for ch in json.loads(rep.read_text(encoding="utf-8"))["changes"]:
        m = _SUBJ.match(ch["symbol"])
        by.setdefault(int(m.group(1)) if m else -1, []).append(ch)
    return by


def report_verdict(changes: list[dict]) -> str:
    sev = {ch["severity"] for ch in changes}
    return (
        "no_change"
        if not changes
        else "breaking"
        if "breaking" in sev
        else "api_break"
        if "api_break" in sev
        else ",".join(sorted(sev))
    )


def batch_summary(
    rows: list[dict],
    findings: dict[int, list[dict]],
    call_bad: list,
    abi_bad: list,
    build_seconds: float,
    compare_seconds: float,
    *,
    extra_call_counts: dict[str, int] | None = None,
) -> dict:
    return {
        "call_agree": len(rows) - len(call_bad),
        "call_disagree": len(call_bad),
        "call_compatible": sum(row["call"] for row in rows),
        **(extra_call_counts or {}),
        "abicheck_agree": len(rows) - len(abi_bad),
        "abicheck_disagree": len(abi_bad),
        "stray_findings": len(findings.get(-1, [])),
        "call_examples": call_bad[:5],
        "abicheck_examples": abi_bad[:5],
        "seconds_build_and_run": round(build_seconds, 2),
        "seconds_abicheck": round(compare_seconds, 2),
    }


def batch_main(
    description: str,
    load_export: Callable[[], dict],
    check_batch: Callable[[Path, list[dict], list[dict], tuple[str, ...]], dict],
    argv: list[str] | None,
) -> int:
    ap = argparse.ArgumentParser(description=description.split("\n\n")[0])
    ap.add_argument("out", type=Path)
    ap.add_argument("--reduced", action="store_true", help="only class representatives")
    ap.add_argument("--compilers", default="gcc,clang")
    a = ap.parse_args(argv)
    data = load_export()
    rows, classes = data["rows"], data["classes"]
    if a.reduced:
        rows = [r for r in rows if r["rep"]]
    t0 = time.perf_counter()
    res = check_batch(a.out, rows, classes, tuple(a.compilers.split(",")))
    res["mode"] = "batch " + ("reduced" if a.reduced else "full")
    res["wall_seconds"] = round(time.perf_counter() - t0, 2)
    (a.out / "summary.json").write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))
    failed = any(
        c["call_disagree"] or c["abicheck_disagree"] or c["stray_findings"]
        for c in res["compilers"].values()
    )
    return 1 if failed else 0
