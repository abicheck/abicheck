# SPDX-License-Identifier: Apache-2.0
"""Compare LiveInspect with saved live_replay.sh results, without loading ELF files.

python -B -m formal.experiments.live_compare /tmp/live --out /tmp/checked.json

LD_DEBUG gives object order and symbol bindings. Individual store addresses
and values are reconstructed from the input ELF files at fixed model bases.
The reconstruction assumes eager relocation in RELA order for these ordinary
x86-64 objects. It covers the specified relocations, not every loader store.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile

from .data_relocation import write_json
from .live_tables import require
from .owner_reads import BEFORE, CASES, LEFT, RIGHT, SHARED, Scenario, host, recheck

Report = dict[str, Any]
BASE = {
    "client": 0,  # ET_EXEC offsets already include its link address.
    LEFT: 0x402000,
    RIGHT: 0x404000,
    "early": 0x406000,
    "late": 0x406000,
    "before": 0x40A000,
}
BOUNDARY = Scenario("boundary", "equal", None)


def inputs(root: Path, case: Scenario) -> dict[str, Path]:
    paths = {name: root / name for name in ("client", LEFT, RIGHT)}
    for role in case.order:
        if getattr(case, role):
            paths[role] = root / case.name / role / SHARED
    if case.before:
        paths["before"] = root / "preload" / case.before / BEFORE
    return paths


def exported(path: Path, name: str) -> int:
    # The actual TAG_1.0 binding identifies the provider even if that
    # provider has not processed its own relocations when lookup occurs.
    with path.open("rb") as stream:
        symtab = ELFFile(stream).get_section_by_name(".dynsym")
        (sym,) = symtab.get_symbol_by_name(name)
        require(isinstance(sym["st_shndx"], int), (path, name))
        return sym["st_value"]


def reconstruct(paths: dict[str, Path], row: Report) -> list[list[int]]:
    stop = row["failure"] or "ready"
    order = row["relocation_order"]
    expected = [row["selected"], RIGHT, LEFT]
    if "before" in paths:
        expected.append("before")
    expected.append("client")
    stop_at = {
        "dependency": 0,
        "version": 0,
        "missingPeer": 2,
        "missingSlot": 3,
        "ready": len(expected),
    }[stop]
    require(order == expected[:stop_at], (row["case"], order))

    bindings = iter(row["bindings"])
    missing = {"missingPeer": (RIGHT, "peer"), "missingSlot": (LEFT, "slot")}.get(stop)
    writes = []
    for obj in order:
        # The object with the first missing symbol is present in the trace.
        # Its GLOB_DAT is the first uncommitted store.
        with paths[obj].open("rb") as stream:
            elf = ELFFile(stream)
            rel = elf.get_section_by_name(
                ".rela.plt" if obj == "client" else ".rela.dyn"
            )
            symbols = elf.get_section(rel["sh_link"])
            kind = {"client": 7, LEFT: 6, RIGHT: 6}.get(obj, 8)
            require(rel.num_relocations() == (1 if kind == 6 else 2), paths[obj])
            for r in rel.iter_relocations():
                require(r["r_info_type"] == kind, (obj, r))
                if kind == 8:
                    require(r["r_info_sym"] == 0, (obj, r))
                    value = BASE[obj] + r["r_addend"]
                else:
                    name = symbols.get_symbol(r["r_info_sym"]).name
                    require(r["r_addend"] == 0, (obj, name))
                    if (obj, name) == missing:
                        missing = None
                        break
                    request, bound, winner = next(bindings)
                    require(
                        (request, bound) == (obj, name), (obj, name, request, bound)
                    )
                    value = BASE[winner] + exported(paths[winner], name)
                writes.append([BASE[obj] + r["r_offset"], value])
    require(missing is None and next(bindings, None) is None, row["case"])
    return writes


def inspect(paths: dict[str, Path], case: Scenario) -> Report:
    roles = ("client", LEFT, RIGHT, *case.order, "before")
    result = subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "LiveInspect.lean",
            "--",
            *(paths.get(k, "-") for k in roles),
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )
    if result.returncode:
        raise ValueError(f"{case.name}: Lean rejected the inputs: {result}")
    return json.loads(result.stdout)


def compare(root: Path, std: str, check_lean: bool) -> Report:
    images = root / "images" / std
    controls = root / "controls" / std
    receipt = json.loads((images / "receipt.json").read_text(encoding="utf-8"))
    require(host(images) == host(controls) == receipt["host"], (std, "changed host"))
    require(len(receipt["cases"]) == len(CASES), std)
    checked = {}
    for i, case in enumerate((*CASES, BOUNDARY)):
        source = controls if case == BOUNDARY else images
        # Re-read both loader traces and the probe. No previous Lean results
        # or predicted symbol routes are inputs to the store reconstruction.
        row = recheck(source, case)
        if case != BOUNDARY:
            require(row == receipt["cases"][i], (std, case.name))
        paths = inputs(source, case)
        expected = dict(
            route=row["route"],
            expected=row["expected"],
            writes=reconstruct(paths, row),
            stop=row["failure"] or "ready",
        )
        if check_lean:
            actual = inspect(paths, case)
            require(actual == expected, (std, case.name, expected, actual))
        checked[case.name] = {
            **expected,
            "relocation_order": row["relocation_order"],
            "bindings": row["bindings"],
            "files": {role: f["sha256"] for role, f in row["files"].items()},
        }
    return dict(compiler=receipt["compiler"], host=receipt["host"], cases=checked)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--native-only", action="store_true", help="reconstruct without comparing Lean"
    )
    args = parser.parse_args()
    root = args.root.resolve()
    runs = {s: compare(root, s, not args.native_only) for s in ("c17", "c++17")}
    require(runs["c17"]["cases"] == runs["c++17"]["cases"], "C and C++ differ")
    report = dict(
        checked_lean=not args.native_only,
        biases=BASE,
        runs=runs,
        evidence="LD_DEBUG object order and symbol bindings, client exit, probe and page events",
        reconstruction="ELF RELA order at fixed biases, stopped before first missing symbol",
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write_json(args.out, report)
    action = "reconstructed" if args.native_only else "matched LiveInspect"
    print(f"{root}: {len(CASES) + 1} cases per language {action}")


if __name__ == "__main__":
    main()
