# SPDX-License-Identifier: Apache-2.0
"""Rebuild Clang L2 coverage gaps with real per-release compilation databases."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from collections import Counter
from pathlib import Path
from shutil import which
from typing import Any

from abiforge.checkers.abicheck import verify_release_evidence
from abiforge.checkers.compile_database import database_snapshot
from abiforge.model.clang_abi import FULL, PAIRS, expected, representative
from abiforge.model.compiler_inventory import option_inventory
from abiforge.run.clang_abi import _judge
from abiforge.run.clang_abi_fixture import build, loader
from abiforge.run.clang_abi_verify import _check, _required, verify


def _snapshot(
    library: Path, driver: str, cpp: bool, side: str, *, build_info: bool = False
):
    snap = database_snapshot(
        library.parent,
        driver,
        cpp,
        side,
        library_name=library.name,
        build_info=library.parent / "compile_commands.json" if build_info else None,
    )
    verify_release_evidence(snap, "clang")
    return snap


def replay(work: Path, driver: str, reference: dict[str, Any]) -> dict[str, Any]:
    verify(reference)
    local = option_inventory(driver)
    if (
        not reference["full"]
        or any(local[k] != reference[k] for k in ("compiler", "target"))
        or local["options"] != reference["help_options"]
    ):
        raise ValueError(
            "recovery requires a complete reference on the same Clang driver"
        )

    counts: Counter[str] = Counter()
    rows = {}
    work = work.resolve()
    client = loader(work, driver)
    for pair in PAIRS:
        data = reference["pairs"][pair.name]
        groups: dict[tuple[int, int], Counter[str]] = {}
        for i, j in FULL:
            row = data["rows"][f"{i}{j}"]
            outcome = _check(pair, (i, j), row["default"], default=True)
            if outcome in ("unobserved", "partial"):
                key = representative(pair, (i, j))
                groups.setdefault(key, Counter())[outcome] += 1
        if not groups:
            continue

        root = work / pair.name
        root.mkdir()
        previous, _, witness = build(
            root / "released",
            driver,
            client,
            pair,
            (0, 0),
            released=True,
            compile_database=True,
        )
        if list(witness) != data["released"]["witness"] or (
            hashlib.sha256(previous.read_bytes()).hexdigest()
            != data["released"]["sha256"]
        ):
            raise ValueError(f"{pair.name}: rebuilt release differs from reference")
        old = _snapshot(previous, driver, pair.cxx, "old")
        old_build_info = _snapshot(previous, driver, pair.cxx, "old", build_info=True)

        for (i, j), aliases in sorted(groups.items()):
            name = f"{i}{j}"
            original = data["rows"][name]
            library, _, witness = build(
                root / name,
                driver,
                client,
                pair,
                (i, j),
                compile_database=True,
            )
            if list(witness) != original["witness"] or (
                hashlib.sha256(library.read_bytes()).hexdigest() != original["sha256"]
            ):
                raise ValueError(
                    f"{pair.name}/{name}: rebuilt provider differs from reference"
                )
            new = _snapshot(library, driver, pair.cxx, "new")
            observed = _judge(old, new)
            status = _check(pair, (i, j), observed, default=False)
            if status != "targeted" or observed != original["matched"]:
                raise ValueError(
                    f"{pair.name}/{name}: database replay differs from explicit flags"
                )
            new_build_info = _snapshot(
                library, driver, pair.cxx, "new", build_info=True
            )
            observed_build_info = _judge(old_build_info, new_build_info)
            if any(
                finding not in observed_build_info["findings"]
                for finding in observed["findings"]
            ):
                raise ValueError(
                    f"{pair.name}/{name}: --build-info replay lost header findings"
                )
            counts.update(aliases)
            rows[f"{pair.name}/{name}"] = {
                "histories": dict(aliases),
                "missing_without_database": [
                    {"kind": axis.kind, "subject": axis.subject}
                    for axis, before, after in zip(
                        pair.axes,
                        expected(pair, (0, 0)),
                        expected(pair, (i, j)),
                        strict=True,
                    )
                    if before != after
                    and axis.kind
                    and _required(axis, default=True) is None
                ],
                "header_only": original["default"],
                "database": observed,
                "build_info": observed_build_info,
                "sha256": original["sha256"],
            }
    return {
        "compiler": local["compiler"],
        "target": local["target"],
        "replacements": len(rows),
        "recovered_histories": dict(counts),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang-19")
    args = parser.parse_args()
    driver = which(args.cc)
    if driver is None:
        parser.error(f"compiler not found: {args.cc}")
    reference = json.loads(args.reference.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as directory:
        report = replay(Path(directory), driver, reference)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
