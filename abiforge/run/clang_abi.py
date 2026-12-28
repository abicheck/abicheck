# SPDX-License-Identifier: Apache-2.0
"""Replay interacting ABI options with and without provider header flags."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import tempfile
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING, Any

from abiforge.checkers.abicheck import CHECKER, snapshot, verify_release_evidence
from abiforge.model.clang_abi import PAIRS, Pair, expected, flags, schedule
from abiforge.model.compiler_inventory import option_inventory
from abiforge.run.clang_abi_fixture import build, loader
from abiforge.run.clang_abi_limits import probe_limits
from abiforge.run.clang_abi_verify import check_target, inventory, summarize

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot


def _scan(
    cc: str,
    pair: Pair,
    library: Path,
    header: Path,
    opts: tuple[str, ...],
    version: str,
) -> AbiSnapshot:
    snap = snapshot(
        library,
        [header],
        version=version,
        is_cxx=pair.cxx,
        backend="clang",
        gcc_options=" ".join(opts),
        compiler=cc,
        public_dump=True,
    )
    verify_release_evidence(snap, "clang")
    return snap


def _judge(
    old: AbiSnapshot, new: AbiSnapshot, *, include_text: bool = False
) -> dict[str, Any]:
    result = CHECKER.judge(old, new)
    return {
        "verdict": result.verdict,
        "kinds": sorted(result.kinds),
        "findings": sorted(
            [
                [
                    f.kind,
                    f.symbol,
                    f.impact,
                    f.field_name,
                    f.old_value,
                    f.new_value,
                    f.qualified_name,
                    list(f.affected_symbols),
                    f.contract_relevance,
                    *([f.text] if include_text else []),
                ]
                for f in result.findings
            ],
            key=json.dumps,
        ),
    }


def measure(
    root: Path, cc: str, client: Path, pair: Pair, full: bool
) -> dict[str, Any]:
    root.mkdir()
    old, header, baseline = build(
        root / "released", cc, client, pair, (0, 0), released=True
    )
    if baseline != expected(pair, (0, 0)):
        raise ValueError(f"{pair.name}: unexpected released witness {baseline}")
    standard = (f"-std={pair.std}", "-O2")
    before = _scan(cc, pair, old, header, flags(pair, (0, 0)), "old")
    default = _scan(cc, pair, old, header, standard, "old")
    rows = {}
    for cell in schedule(pair, full):
        name = "".join(map(str, cell))
        library, h, witness = build(root / name, cc, client, pair, cell)
        if (
            h.read_bytes() != header.read_bytes()
            or library.read_bytes() == old.read_bytes()
        ):
            raise ValueError(
                f"{pair.name}/{name}: expected same header and different providers"
            )
        if witness != expected(pair, cell):
            raise ValueError(
                f"{pair.name}/{name}: observed {witness}, expected {expected(pair, cell)}"
            )
        opts = flags(pair, cell)
        matched = _scan(cc, pair, library, h, opts, "new")
        blind = _scan(cc, pair, library, h, standard, "new")
        rows[name] = {
            "flags": list(opts),
            "sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
            "witness": list(witness),
            "matched": _judge(before, matched),
            "default": _judge(default, blind),
        }
    return {
        "released": {
            "witness": list(baseline),
            "sha256": hashlib.sha256(old.read_bytes()).hexdigest(),
        },
        "rows": rows,
    }


def audit(work: Path, cc: str, *, full: bool = False) -> dict[str, Any]:
    driver = which(cc)
    if not driver or (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("requires native Linux x86-64 and Clang")
    inv = option_inventory(driver)
    check_target(inv["compiler"], inv["target"])
    limits = probe_limits(work, driver)
    client = loader(work, driver)
    pairs = {}
    for pair in PAIRS:
        pairs[pair.name] = measure(work / pair.name, driver, client, pair, full)
        print(f"measured {pair.name}", flush=True)
    return {
        "limits": limits,
        "help_options": inv["options"],
        "inventory": inventory(inv["options"]),
        "compiler": inv["compiler"],
        "target": inv["target"],
        "full": full,
        "pairs": pairs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang-19")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        report = audit(Path(folder), args.cc, full=args.full)
    report["summary"] = summarize(report)
    print(report["summary"])
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
