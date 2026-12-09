# SPDX-License-Identifier: Apache-2.0
"""Generate and compare a pair of Fortran compiler modules."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

_SOURCE = """module provider
  integer, parameter :: original = 7
end module
module witness
  use provider, only: alias => original
  implicit none
  private
  public :: alias, stable, stable_generic, {entry}
  integer, parameter :: stable = 1, hidden = 2, {entry} = 3
  interface stable_generic
    module procedure implementation
  end interface
contains
  integer function implementation()
    implementation = stable
  end function
end module
"""
_EXPECTED = {
    ("fortran_module_name_removed", "witness::retired"),
    ("fortran_module_name_added", "witness::replacement"),
}


def replay(out: Path, compiler: Path, *, gnu: bool = False) -> dict[str, object]:
    out, compiler = out.resolve(), compiler.resolve()
    command = [sys.executable, "-m", "abicheck"]
    env = dict(os.environ) if gnu else {**os.environ, "ABICHECK_IFX": str(compiler)}
    module_option = "-J" if gnu else "-module"
    syntax_option = "-fsyntax-only" if gnu else "-syntax-only"
    driver = [str(compiler), "-fno-use-linker-plugin"] if gnu else [str(compiler)]
    modules, snapshots, witnesses = [], [], {}
    for side, entry in (("old", "retired"), ("new", "replacement")):
        directory = out / side
        directory.mkdir(parents=True, exist_ok=True)
        source = directory / "source.f90"
        source.write_text(_SOURCE.format(entry=entry))
        subprocess.run(
            [*driver, syntax_option, module_option, str(directory), str(source)],
            check=True,
        )
        caller = directory / "caller.f90"
        caller.write_text(
            "program caller\nuse witness, only: retired, alias, stable, stable_generic\nend program\n"
        )
        witness = subprocess.run(
            [*driver, syntax_option, "-I", str(directory), str(caller)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        witnesses[side] = witness.returncode
        (directory / "caller.log").write_text(witness.stderr)
        module, snapshot = directory / "witness.mod", directory / "witness.json"
        subprocess.run(
            [*command, "dump", str(module), "-o", str(snapshot)], check=True, env=env
        )
        modules.append(module)
        snapshots.append(snapshot)
    result: dict[str, object] = {"caller_exit": witnesses}
    ok = witnesses["old"] == 0 and witnesses["new"] != 0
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
        findings = {(row["kind"], row["symbol"]) for row in report["changes"]}
        ok &= findings == _EXPECTED
        result[mode] = {"exit": compared.returncode, "findings": sorted(findings)}
    result["matches"] = ok
    (out / "receipt.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    compilers = parser.add_mutually_exclusive_group(required=True)
    compilers.add_argument("--ifx", type=Path)
    compilers.add_argument("--gfortran", type=Path)
    args = parser.parse_args()
    return int(
        not replay(args.out, args.gfortran or args.ifx, gnu=args.gfortran is not None)[
            "matches"
        ]
    )


if __name__ == "__main__":
    raise SystemExit(main())
