# SPDX-License-Identifier: Apache-2.0
"""Verify binary-depth object types and alignments against a compiled consumer."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from abicheck.serialization import load_snapshot, save_snapshot

from .single_factors import run

_DECLARATIONS = """extern int stable;
extern {spelling} payload;
_Alignas({alignment}) extern int aligned;
"""
_DEFINITIONS = """#include "api.h"
{neighbor}
int stable = 1;
{spelling} payload = 2;
_Alignas({alignment}) int aligned = 3;
"""
_CLIENT = """#include "api.h"
_Static_assert(sizeof(payload) == sizeof(int), "frozen object type");
_Static_assert(__alignof__(aligned) == 16, "frozen object alignment");
"""
_UNCHANGED = '#include "api.h"\n_Static_assert(sizeof(stable) == sizeof(int), "stable object type");\n'


def replay(out: Path, compiler: str) -> dict[str, object]:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    command = [sys.executable, "-m", "abicheck"]
    flags = ["-std=c11"]
    snapshots: dict[str, list[Path]] = {"binary": [], "headers": []}
    clients = {}
    for side, spelling, alignment, neighbor in (
        ("old", "int", 16, ""),
        ("new", "long long", 4, "int neighbor = 4;"),
    ):
        root = out / side
        root.mkdir(exist_ok=True)
        header, library = root / "api.h", root / "libprobe.so"
        additions = "extern int neighbor;\n" if neighbor else ""
        header.write_text(
            additions + _DECLARATIONS.format(spelling=spelling, alignment=alignment)
        )
        provider = _DEFINITIONS.format(
            spelling=spelling, alignment=alignment, neighbor=neighbor
        )
        run(
            [
                compiler,
                *flags,
                "-g",
                "-shared",
                "-fPIC",
                "-x",
                "c",
                "-",
                "-o",
                str(library),
            ],
            root,
            provider,
        )
        for name, text in (("frozen", _CLIENT), ("stable", _UNCHANGED)):
            result = run(
                [compiler, *flags, "-fsyntax-only", "-x", "c", "-"],
                root,
                text,
                check=False,
            )
            (root / f"{name}.log").write_text(result.stderr)
            clients[f"{side}_{name}"] = result.returncode
            if (result.returncode == 0) != (side == "old" or name == "stable"):
                raise ValueError(result.stderr)
        for mode, context in (
            ("binary", ["--depth", "binary"]),
            (
                "headers",
                [
                    "-H",
                    str(header),
                    "--set",
                    "compile.lang=c",
                    "--set",
                    "compile.std=c11",
                ],
            ),
        ):
            snapshot = root / f"{mode}.json"
            run([*command, "dump", str(library), *context, "-o", str(snapshot)], root)
            snapshots[mode].append(snapshot)

    legacy = load_snapshot(snapshots["headers"][0])
    metadata = legacy.declarations.debug_layout
    if metadata is None:
        raise ValueError("the fixture requires DWARF")
    metadata.variable_signatures = None
    legacy_path = out / "legacy-snapshot.json"
    save_snapshot(legacy, legacy_path)

    comparisons = {}
    required = {("var_type_changed", "payload"), ("var_alignment_changed", "aligned")}
    for label, paths in (
        *snapshots.items(),
        ("mixed", [snapshots["binary"][0], snapshots["headers"][1]]),
        ("legacy", [legacy_path, snapshots["headers"][0]]),
    ):
        path = out / f"{label}.json"
        result = subprocess.run(
            [
                *command,
                "compare",
                *map(str, paths),
                "--depth",
                "binary",
                "-o",
                f"json={path}",
            ],
            timeout=60,
            capture_output=True,
            text=True,
            check=False,
        )
        report = json.loads(path.read_text())
        findings = {(row["kind"], row["symbol"]) for row in report["changes"]}
        if any(symbol == "stable" for _, symbol in findings):
            raise ValueError((label, findings, result.returncode, result.stderr))
        if label == "legacy":
            if findings or result.returncode != 0:
                raise ValueError((label, findings, result.returncode, result.stderr))
        elif not required <= findings or result.returncode != 4:
            raise ValueError((label, findings, result.returncode, result.stderr))
        comparisons[label] = {
            "findings": sorted(findings),
            "verdict": report["verdict"],
            "exit": result.returncode,
        }
    if not comparisons["binary"] == comparisons["headers"] == comparisons["mixed"]:
        raise ValueError(comparisons)
    receipt = {"clients": clients, "comparisons": comparisons}
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang")
    options = parser.parse_args()
    replay(options.output, options.cc)


if __name__ == "__main__":
    main()
