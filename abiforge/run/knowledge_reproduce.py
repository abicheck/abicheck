"""Re-run the knowledge witness receipt on its pinned compilers (ADR-098 D8).

``abiforge/receipts/knowledge/toolchains.lock.json`` pins how every compiler
the receipt ran is obtained: a container image by digest, an Ubuntu apt
snapshot, and the exact package versions per toolchain. CI installs each
pinned toolchain in that image and runs::

    python3 -m abiforge.run.knowledge_reproduce verify gcc12

which re-runs every probe on that compiler and fails when the compiler is not
the one the receipt names (its version banner differs) or when any probe's
outcome differs from the committed observation. ``matrix`` prints the CI
matrix, one entry per locked toolchain, so the workflow never lists them by
hand.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from abiforge.run import knowledge_witness

KNOWLEDGE = Path(__file__).resolve().parents[1] / "receipts" / "knowledge"
RECEIPT = KNOWLEDGE / "receipt.json"
LOCK = KNOWLEDGE / "toolchains.lock.json"


def _load(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def matrix(lock: dict[str, Any]) -> dict[str, Any]:
    """The GitHub Actions matrix: one entry per locked toolchain."""
    return {
        "include": [
            {
                "toolchain": key,
                "packages": " ".join(
                    f"{name}={version}"
                    for name, version in sorted(t["packages"].items())
                ),
            }
            for key, t in sorted(lock["toolchains"].items())
        ]
    }


def verify(key: str, receipt: dict[str, Any], lock: dict[str, Any]) -> list[str]:
    """Every way the locked compiler *key* disagrees with the receipt; empty
    when it reproduces it."""
    entry = lock["toolchains"].get(key)
    if entry is None:
        return [f"{key}: not in the toolchain lock"]
    if key not in receipt.get("toolchains", {}):
        return [f"{key}: not in the receipt"]
    compiler = knowledge_witness.Compiler(entry["family"], entry["cc"], entry["cxx"])
    found = knowledge_witness.toolchain_key(compiler)
    if found is None:
        return [f"{key}: {entry['cc']} is not installed"]
    if found != (key, receipt["toolchains"][key]):
        return [
            f"{key}: {entry['cc']} is {found[1]!r}, the receipt ran "
            f"{receipt['toolchains'][key]!r}"
        ]
    committed = {
        o["probe"]: {k: v for k, v in o.items() if k != "toolchain"}
        for o in receipt.get("observations", [])
        if o.get("toolchain") == key
    }
    problems = []
    for probe in knowledge_witness.PROBES:
        if probe.id not in committed:
            problems.append(f"{key}: the receipt has no observation of {probe.id}")
            continue
        live = knowledge_witness.observe(compiler, probe)
        recorded = committed[probe.id]
        # The whole observation, not only ``changed``: a different size, a
        # different flag spelling, or a rejection where the receipt measured
        # (or the reverse) is a different witness.
        differing = sorted(
            f
            for f in set(live) | set(recorded)
            if (f in live) != (f in recorded) or live.get(f) != recorded.get(f)
        )
        if differing:
            problems.append(
                f"{key}: {probe.id} differs in {', '.join(differing)}: observed "
                f"{ {f: live.get(f, '<absent>') for f in differing} }, the receipt has "
                f"{ {f: recorded.get(f, '<absent>') for f in differing} }"
            )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("matrix", help="print the CI matrix as JSON")
    v = sub.add_parser("verify", help="re-run every probe on one locked toolchain")
    v.add_argument("toolchain")
    args = parser.parse_args(argv)
    lock = _load(LOCK)
    if args.cmd == "matrix":
        print(json.dumps(matrix(lock), sort_keys=True))
        return 0
    problems = verify(args.toolchain, _load(RECEIPT), lock)
    for p in problems:
        print(p, file=sys.stderr)
    if not problems:
        print(f"{args.toolchain}: reproduces the receipt")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
