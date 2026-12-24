# SPDX-License-Identifier: Apache-2.0
"""Generate GNU Fortran record compatibility controls and compare both formats."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
from pathlib import Path

from abiforge.checkers import warm_cli

from .fortran_modules import _check_caller

_SOURCE = """module record_probe
  type :: payload
    sequence
    integer(kind={kind}) :: tag
    integer(kind=4) :: value
  end type
  type :: pair
    sequence
    integer(kind=4) :: {order}
  end type
end module
"""
_FROZEN = """program test
  use record_probe, only: payload
  type(payload) :: member
  integer, parameter :: assertion = 1 / merge(1, 0, storage_size(member) == 64)
end program
"""


def replay(out: Path, compiler: Path) -> dict[str, object]:
    out, compiler = out.resolve(), compiler.resolve()
    driver = [str(compiler), "-fno-use-linker-plugin", "-fsyntax-only"]
    command = warm_cli.command()
    env = {**os.environ, "ABICHECK_GFORTRAN": str(compiler)}
    modules, snapshots, callers = [], [], {}
    for side, kind, order in (("old", 4, "left, right"), ("new", 8, "right, left")):
        work = out / side
        work.mkdir(parents=True, exist_ok=True)
        source = work / "record_probe.f90"
        source.write_text(_SOURCE.format(kind=kind, order=order), encoding="ascii")
        subprocess.run([*driver, "-J", str(work), str(source)], timeout=30, check=True)
        callers[side] = _check_caller(driver, work, "frozen", _FROZEN)
        module, snapshot = work / "record_probe.mod", work / "record_probe.json"
        subprocess.run(
            [*command, "dump", str(module), "-o", str(snapshot)],
            env=env,
            timeout=40,
            check=True,
        )
        modules.append(module)
        snapshots.append(snapshot)

    expected = sorted(
        [
            (
                "fortran_module_record_components_changed",
                "record_probe::payload",
                "tag: INTEGER 4, value: INTEGER 4",
                "tag: INTEGER 8, value: INTEGER 4",
            ),
            (
                "fortran_module_record_components_changed",
                "record_probe::pair",
                "left: INTEGER 4, right: INTEGER 4",
                "right: INTEGER 4, left: INTEGER 4",
            ),
            ("type_size_changed", "record_probe::payload", "64", "128"),
            ("type_field_offset_changed", "record_probe::payload", "32", "64"),
            ("type_field_offset_changed", "record_probe::pair", "0", "32"),
            ("type_field_offset_changed", "record_probe::pair", "32", "0"),
        ]
    )
    result: dict[str, object] = {"caller_exit": callers}
    matches = callers["old"] == 0 and callers["new"] != 0
    for mode, inputs in (("live", modules), ("stored", snapshots)):
        output = out / f"{mode}.json"
        compared = subprocess.run(
            [*command, "compare", *map(str, inputs), "-o", f"json={output}"],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        (out / f"{mode}.log").write_text(compared.stdout + compared.stderr)
        report = json.loads(output.read_text())
        findings = sorted(
            (row["kind"], row["symbol"], row["old_value"], row["new_value"])
            for row in report["changes"]
        )
        matches &= (
            findings == expected
            and compared.returncode == 4
            and report["verdict"] == "BREAKING"
        )
        result[mode] = {
            "exit": compared.returncode,
            "verdict": report["verdict"],
            "findings": findings,
        }
    result["matches"] = matches
    (out / "receipt.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--gfortran", type=Path, required=True)
    args = parser.parse_args()
    return int(not replay(args.out, args.gfortran)["matches"])


if __name__ == "__main__":
    raise SystemExit(main())
