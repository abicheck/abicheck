# SPDX-License-Identifier: Apache-2.0
"""Verify binary-depth object types and alignments against a compiled consumer."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from abiforge.checkers import warm_cli
from abiforge.checkers.abicheck_readers import write_legacy_dwarf_snapshot

from .single_factors import run

_DECLARATIONS = """extern int stable;
extern {spelling} payload;
_Alignas({alignment}) extern int aligned;
typedef unsigned int equivalent_t;
equivalent_t equivalent_control(void);
{result} equivalent_value(void);
void equivalent_argument({result} input);
"""
_DEFINITIONS = """#include "api.h"
{neighbor}
int stable = 1;
{spelling} payload = 2;
_Alignas({alignment}) int aligned = 3;
equivalent_t equivalent_control(void) {{ return 5; }}
{result} equivalent_value(void) {{ return 7; }}
void equivalent_argument({result} input) {{ (void)input; }}
"""
_CLIENT = """#include "api.h"
_Static_assert(sizeof(payload) == sizeof(int), "frozen object type");
_Static_assert(__alignof__(aligned) == 16, "frozen object alignment");
"""
_UNCHANGED = """#include "api.h"
_Static_assert(sizeof(stable) == sizeof(int), "stable object type");
_Static_assert(_Generic(equivalent_value(), unsigned int: 1, default: 0), "stable result type");
void (*unchanged_argument)(unsigned int) = equivalent_argument;
"""


def replay(out: Path, compiler: str) -> dict[str, object]:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    command = warm_cli.command()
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
        result_type = "equivalent_t" if side == "old" else "unsigned int"
        header.write_text(
            additions
            + _DECLARATIONS.format(
                spelling=spelling, alignment=alignment, result=result_type
            )
        )
        provider = _DEFINITIONS.format(
            spelling=spelling,
            alignment=alignment,
            neighbor=neighbor,
            result=result_type,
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

    legacy_path = out / "legacy-snapshot.json"
    write_legacy_dwarf_snapshot(
        snapshots["headers"][0], legacy_path, "variable_signatures"
    )

    comparisons = {}
    required = {
        ("var_type_changed", "payload"),
        ("var_alignment_changed", "aligned"),
    }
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
        # ``equivalent_t`` is another name of ``unsigned int``, not a type. A
        # snapshot of headers read at binary depth has no typedefs, and says
        # that the spelling changed (docs/contribute/known-gaps.md).
        respelled = {
            ("abi_equivalent_type_changed", "equivalent_value"),
            ("abi_equivalent_type_changed", "equivalent_argument"),
        }
        if label in ("headers", "mixed"):
            if not respelled <= findings:
                raise ValueError((label, "the recorded gap is closed", findings))
            findings -= respelled
        unexpected = respelled | {
            ("func_return_changed", "equivalent_value"),
            ("func_params_changed", "equivalent_argument"),
        }
        if findings & unexpected or any(symbol == "stable" for _, symbol in findings):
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
