# SPDX-License-Identifier: Apache-2.0
"""Audit guarded Clang L2 comparisons with frozen ELF import probes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from collections import Counter
from pathlib import Path
from shutil import which
from typing import Any

from abiforge.model.clang_abi import PAIRS, Pair, flags, key, representative
from abiforge.model.compiler_inventory import option_inventory
from abiforge.run.clang_abi_fixture import _run, build, loader
from abiforge.run.clang_abi_verify import verify


def _freeze(driver: str, library: Path, symbol: str, client: Path) -> None:
    # Bind the exact released ELF name at process startup. The test never
    # invokes the imported function or assumes its C/C++ calling convention.
    source = client.with_suffix(".c")
    source.write_text(
        f'extern void imported(void) __asm__("{symbol}");\n'
        "static void (*volatile address)(void) = imported;\n"
        "int main(void) { return address == 0; }\n",
        encoding="utf-8",
    )
    _run(
        [driver, str(source), str(library), "-Wl,-z,now", "-o", str(client)],
        client.parent,
    )
    undefined = _run(["nm", "-D", "--undefined-only", str(client)], client.parent)
    if symbol not in {line.split()[-1] for line in undefined.splitlines()}:
        raise ValueError(f"frozen client is missing the import of {symbol}")


def _load(client: Path, library: Path, symbol: str) -> str:
    proc = subprocess.run(
        [str(client)],
        cwd=client.parent,
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "LD_LIBRARY_PATH": str(library.parent), "LC_ALL": "C"},
    )
    if proc.returncode == 0 and not proc.stdout and not proc.stderr:
        return "loaded"
    if (
        proc.returncode == 127
        and not proc.stdout
        and proc.stderr.rstrip().endswith(f"undefined symbol: {symbol}")
    ):
        return "missing-import"
    raise ValueError(
        f"{client.name}/{library.parent.name}: unexpected loader result {proc}"
    )


_CALL_CLIENTS = {
    "c-inline": (
        "extern int next_id(void); extern int extension(void);\n"
        "int main(void) { return next_id() != 9 || extension() != 8; }\n"
    ),
    "libstdcxx": (
        '#include "api.h"\n#include <string>\n'
        'int main() { std::string s("legacy"); std::vector<int> v{2, 3}; '
        "return call(&s) != 11 || visit(&v) != 12; }\n"
    ),
}


def _freeze_calls(root: Path, driver: str, pair: Pair, library: Path) -> Path:
    source = root / ("frozen.cpp" if pair.cxx else "frozen.c")
    source.write_text(_CALL_CLIENTS[pair.name], encoding="utf-8")
    client = root / "call-client"
    _run(
        [
            driver,
            *flags(pair, (0, 0)),
            "-I",
            str(library.parent),
            str(source),
            str(library),
            *(["-lstdc++"] if pair.cxx else []),
            "-Wl,-z,now",
            "-o",
            str(client),
        ],
        root,
    )
    return client


def _execute_calls(client: Path, library: Path) -> None:
    subprocess.run(
        [str(client)],
        cwd=client.parent,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
        env={**os.environ, "LD_LIBRARY_PATH": str(library.parent), "LC_ALL": "C"},
    )


def replay(work: Path, driver: str, reference: dict[str, Any]) -> dict[str, Any]:
    verify(reference)
    local = option_inventory(driver)
    if (
        not reference["full"]
        or any(local[k] != reference[k] for k in ("compiler", "target"))
        or local["options"] != reference["help_options"]
    ):
        raise ValueError(
            "refusal audit requires a complete reference on the same Clang driver"
        )

    work = work.resolve()
    probe = loader(work, driver)
    rows = {}
    totals: Counter[str] = Counter()
    for pair in PAIRS:
        data = reference["pairs"][pair.name]
        groups: Counter[tuple[int, int]] = Counter()
        for name, row in data["rows"].items():
            if row["matched"]["verdict"] == "REFUSED":
                groups[representative(pair, (int(name[0]), int(name[1])))] += 1
        if not groups:
            continue

        root = work / pair.name
        root.mkdir()
        old, _, baseline = build(
            root / "released", driver, probe, pair, (0, 0), released=True
        )
        if hashlib.sha256(old.read_bytes()).hexdigest() != data["released"]["sha256"]:
            raise ValueError(f"{pair.name}: release digest differs from reference")
        clients = tuple(root / f"client-{index}" for index in range(len(pair.axes)))
        symbols = tuple(axis.subject for axis in pair.axes)
        for client, symbol in zip(clients, symbols, strict=True):
            _freeze(driver, old, symbol, client)
            if _load(client, old, symbol) != "loaded":
                raise ValueError(
                    f"{pair.name}: released import {symbol} did not resolve"
                )

        call_client = None
        if pair.name in _CALL_CLIENTS:
            call_client = _freeze_calls(root, driver, pair, old)
            _execute_calls(call_client, old)

        for cell, aliases in sorted(groups.items()):
            name = f"{cell[0]}{cell[1]}"
            library, _, witness = build(root / name, driver, probe, pair, cell)
            expected = data["rows"][name]
            if (
                hashlib.sha256(library.read_bytes()).hexdigest() != expected["sha256"]
                or list(witness) != expected["witness"]
                or baseline != tuple(data["released"]["witness"])
            ):
                raise ValueError(
                    f"{pair.name}/{name}: rebuilt evidence differs from reference"
                )
            imports = {
                symbol: _load(client, library, symbol)
                for client, symbol in zip(clients, symbols, strict=True)
            }
            for symbol, value in zip(symbols, witness, strict=True):
                if value != ("present" if imports[symbol] == "loaded" else "absent"):
                    raise ValueError(
                        f"{pair.name}/{name}: loader disagrees for {symbol}"
                    )
            outcome = (
                "missing-import" if "missing-import" in imports.values() else "loaded"
            )
            calls = "not-run"
            if outcome == "loaded":
                # The frozen declarations are valid here because every tested
                # setting returned to its released value after cancellation.
                if call_client is None or key(cell) != (0, 0):
                    raise ValueError(f"{pair.name}/{name}: unverified call profile")
                _execute_calls(call_client, library)
                calls = "passed"
                totals["calls-passed"] += aliases
            totals[outcome] += aliases
            rows[f"{pair.name}/{name}"] = {
                "histories": aliases,
                "imports": imports,
                "outcome": outcome,
                "calls": calls,
                "sha256": expected["sha256"],
            }
    return {
        "compiler": local["compiler"],
        "target": local["target"],
        "replacements": len(rows),
        "call_histories": totals.pop("calls-passed", 0),
        "histories": dict(totals),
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
    evidence = json.loads(args.reference.read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as folder:
        report = replay(Path(folder), driver, evidence)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
