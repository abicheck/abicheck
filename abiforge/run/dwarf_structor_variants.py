# SPDX-License-Identifier: Apache-2.0
"""Compare abstract and emitted Itanium destructor variants in GNU DWARF."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from abiforge.checkers import warm_cli
from abiforge.checkers.abicheck_readers import snapshot_function_symbols

from .single_factors import run

_SOURCE = """struct Base {{ virtual ~Base(); }};
Base::~Base() {{}}
struct Derived : virtual Base {{ virtual int value(); {declaration} }};
int Derived::value() {{ return 1; }}
{definition}
struct Leaf : Derived {{ ~Leaf() override; }};
Leaf::~Leaf() {{}}
"""
_BASE_VARIANT = "_ZN7DerivedD2Ev"
_COMPLETE_VARIANT = "_ZN7DerivedD1Ev"


def replay(out: Path, compiler: str) -> dict[str, object]:
    out = out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    command = warm_cli.command()
    observations = {}
    snapshots = []
    for side, declaration, definition in (
        ("abstract", "", ""),
        ("emitted", "~Derived() override;", "Derived::~Derived() {}"),
    ):
        source = _SOURCE.format(declaration=declaration, definition=definition)
        (out / f"{side}.cpp").write_text(source)
        library, snapshot = out / f"{side}.so", out / f"{side}.json"
        run(
            [
                compiler,
                "-g",
                "-O2",
                "-shared",
                "-fPIC",
                f"{side}.cpp",
                "-o",
                str(library),
            ],
            out,
        )
        elf = run(["readelf", "--dyn-syms", "--wide", str(library)], out).stdout
        debug = run(
            ["readelf", "--debug-dump=info", "--wide", str(library)], out
        ).stdout
        (out / f"{side}.elf.txt").write_text(elf)
        (out / f"{side}.dwarf.txt").write_text(debug)
        die = re.search(
            rf"DW_AT_linkage_name[^\n]*\b{_BASE_VARIANT}\b(.*?)(?=\n\s*<\d+><)",
            debug,
            re.S,
        )
        if die is None or _COMPLETE_VARIANT not in elf:
            raise ValueError(
                f"{side} GNU witness did not emit the expected destructor family"
            )
        expected = side == "emitted"
        run(
            [*command, "dump", str(library), "--depth", "binary", "-o", str(snapshot)],
            out,
        )
        captured = snapshot_function_symbols(snapshot)
        observed = {
            "dynamic_symbol": _BASE_VARIANT in elf,
            "dwarf_low_pc": "DW_AT_low_pc" in die[1],
            "checker_symbol": _BASE_VARIANT in captured,
        }
        if any(present != expected for present in observed.values()):
            raise ValueError((side, observed))
        observations[side] = observed
        snapshots.append(snapshot)

    report = out / "compare.json"
    result = run(
        [
            *command,
            "compare",
            *map(str, snapshots),
            "--depth",
            "binary",
            "-o",
            f"json={report}",
        ],
        out,
        check=False,
    )
    payload = json.loads(report.read_text())
    findings = sorted(
        row["kind"] for row in payload["changes"] if row["symbol"] == _BASE_VARIANT
    )
    # ~Derived overrides Base's virtual destructor in the slot the implicit one
    # already filled, so only the emitted symbol is new.
    if findings != ["func_added"] or result.returncode != 0:
        raise ValueError((findings, result.returncode, result.stderr))
    receipt = {
        "observations": observations,
        "findings": findings,
        "exit": result.returncode,
    }
    (out / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cxx", default="g++")
    options = parser.parse_args()
    replay(options.output, options.cxx)


if __name__ == "__main__":
    main()
