# SPDX-License-Identifier: Apache-2.0
"""Cross-check saved header snapshots against compiled C23 callable signatures."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from abiforge.checkers import warm_cli
from abiforge.checkers.abicheck_readers import write_legacy_dwarf_snapshot
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.toolchains import std_flag_for_driver

_HEADER = """_BitInt({width}) fetch(void);
void push(_BitInt({width}) input);
unsigned _BitInt(32) stable(unsigned _BitInt(32) input);
"""
_PROVIDER = """#include "api.h"
_BitInt({width}) fetch(void) {{ return 2; }}
void push(_BitInt({width}) input) {{ (void)input; }}
unsigned _BitInt(32) stable(unsigned _BitInt(32) input) {{ return input; }}
"""
_CLIENT = """#include "api.h"
_BitInt(64) (*get_existing)(void) = fetch;
void (*set_existing)(_BitInt(64)) = push;
"""
_STABLE_CLIENT = """#include "api.h"
unsigned _BitInt(32) (*unchanged)(unsigned _BitInt(32)) = stable;
"""


def replay(out: Path, compiler: str) -> dict[str, object]:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    standard = std_flag_for_driver(compiler, STANDARD_BY_NAME["c23"])
    if standard is None:
        raise ValueError(f"{compiler} does not support C23")
    flags = [f"-std={standard}"]
    command = warm_cli.command()
    binaries, headers, clients = [], [], {}
    for side, width in (("old", 64), ("new", 128)):
        root = out / side
        root.mkdir(exist_ok=True)
        header = root / "api.h"
        header.write_text(_HEADER.format(width=width))
        source = root / "provider.c"
        source.write_text(_PROVIDER.format(width=width))
        library = root / "libprobe.so"
        subprocess.run(
            [
                compiler,
                *flags,
                "-g",
                "-shared",
                "-fPIC",
                str(source),
                "-o",
                str(library),
            ],
            cwd=root,
            check=True,
            capture_output=True,
            timeout=60,
        )
        for name, client in (("frozen", _CLIENT), ("stable", _STABLE_CLIENT)):
            result = subprocess.run(
                [
                    compiler,
                    *flags,
                    "-pedantic-errors",
                    "-fsyntax-only",
                    "-x",
                    "c",
                    "-",
                ],
                input=client,
                cwd=root,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            (root / f"{name}.log").write_text(result.stderr)
            clients[f"{side}_{name}"] = result.returncode
            if (result.returncode == 0) != (side == "old" or name == "stable"):
                raise ValueError(result.stderr)
        binary_snapshot = root / "binary.json"
        rich_snapshot = root / "headers.json"
        subprocess.run(
            [
                *command,
                "dump",
                str(library),
                "--depth",
                "binary",
                "-o",
                str(binary_snapshot),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        subprocess.run(
            [
                *command,
                "dump",
                str(library),
                "-H",
                str(header),
                "--set",
                "compile.lang=c",
                "--set",
                "compile.std=c23",
                "--set",
                "compile.frontend=clang",
                "-o",
                str(rich_snapshot),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        binaries.append(binary_snapshot)
        headers.append(rich_snapshot)

    legacy_path = out / "legacy.json"
    write_legacy_dwarf_snapshot(headers[0], legacy_path, "function_signatures")
    expected = {
        ("bit_int_width_changed", "fetch"),
        ("bit_int_width_changed", "push"),
        ("func_return_changed", "fetch"),
        ("func_params_changed", "push"),
    }
    comparisons = {}
    for label, pair in (
        ("binary", binaries),
        ("projected", headers),
        ("mixed", [binaries[0], headers[1]]),
        ("legacy", [legacy_path, headers[1]]),
    ):
        report = out / f"{label}.json"
        result = subprocess.run(
            [
                *command,
                "compare",
                *map(str, pair),
                "--depth",
                "binary",
                "-o",
                f"json={report}",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        payload = json.loads(report.read_text())
        findings = {(change["kind"], change["symbol"]) for change in payload["changes"]}
        if label == "legacy":
            # An old side whose snapshot records no signature and defines no
            # type has no type evidence: nothing is found and nothing is clean.
            clean = payload["verdict"] != "UNCONFIRMED" or result.returncode != 1
            if findings or clean:
                raise ValueError((label, findings, result.returncode, result.stderr))
        elif findings != expected or result.returncode != 4:
            raise ValueError((label, findings, result.returncode, result.stderr))
        comparisons[label] = {
            "findings": sorted(findings),
            "verdict": payload["verdict"],
            "exit": result.returncode,
        }
    receipt = {"clients": clients, "comparisons": comparisons}
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang")
    args = parser.parse_args()
    replay(args.output, args.cc)


if __name__ == "__main__":
    main()
