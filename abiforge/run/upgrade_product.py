# SPDX-License-Identifier: Apache-2.0
"""Audit recorded oneDAL releases and replay their projected export losses at Linux L2."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any, cast

from abiforge.checkers.abicheck import CHECKER, snapshot, verify_release_evidence
from abiforge.checkers.protocol import Judgement
from abiforge.run import c_abi_l2
from abiforge.run.upgrade_product_records import BASE, recorded

FOREIGN = ("fortran", "go", "rust")
_SONAME = "libprojected.so.3"
_GCC = ("gcc", "-std=c17", "-O2", "-g0", "-fPIC", "-s")


def _provider(
    folder: Path, header: Path, symbols: dict[str, str], variant: str
) -> Path:
    folder.mkdir(exist_ok=True)
    # The control changes private bytes, leaving all exports and headers intact.
    lines = [
        '#include "api.h"',
        f"static volatile int state = {2 if variant == 'control' else 1};",
    ]
    for tag, symbol in symbols.items():
        if tag != variant:
            lines.append(
                f"int {symbol} = 4096;"
                if tag == "data"
                else f"void {symbol}(void) {{ (void)state; }}"
            )
    source = folder / "api.c"
    source.write_text("\n".join(lines) + "\n")
    binary = folder / _SONAME
    subprocess.run(
        [
            *_GCC,
            "-shared",
            f"-Wl,-soname,{_SONAME}",
            "-I",
            header.parent,
            source,
            "-o",
            binary,
        ],
        check=True,
        timeout=30,
    )
    return binary


def _freeze(old: Path, header: Path, tag: str, symbol: str) -> Path:
    # Take an address, never call an artificial C++ constructor or SYCL stub.
    reference = (
        f"int *volatile ref = &{symbol};"
        if tag == "data"
        else f"void (*volatile ref)(void) = {symbol};"
    )
    source = old.parent / f"{tag}.c"
    source.write_text(
        f'#include "api.h"\n{reference}\nint main(void) {{ return ref == 0; }}\n'
    )
    client = old.parent / tag
    subprocess.run(
        [*_GCC, "-pie", "-I", header.parent, source, old, "-o", client],
        check=True,
        timeout=30,
    )
    return client


def _replay(client: Path, binary: Path, missing: str | None) -> int:
    result = subprocess.run(
        [client],
        env={"LD_LIBRARY_PATH": str(binary.parent), "LD_BIND_NOW": "1", "LC_ALL": "C"},
        capture_output=True,
        text=True,
        timeout=10,
    )
    if missing:
        matches = result.returncode == 127 and result.stderr.strip().endswith(
            f"undefined symbol: {missing}"
        )
    else:
        matches = result.returncode == 0 and not result.stderr
    if not matches:
        raise ValueError(
            f"{binary} against {client}: {result.returncode}, {result.stderr}"
        )
    return result.returncode


def _check(answer: Judgement, tag: str, missing: str | None) -> None:
    if missing is None:
        if answer.verdict != "NO_CHANGE" or answer.findings:
            raise ValueError(f"false positive on a private edit: {answer}")
        return
    kind = "VAR_VISIBILITY_CHANGED" if tag == "data" else "FUNC_VISIBILITY_CHANGED"
    failures = {(f.kind, f.symbol) for f in answer.findings if f.impact == "BREAKING"}
    expected = {(kind, missing)}
    if tag.startswith("csr_"):
        expected.add(("INSTANTIATION_MISSING_FROM_BINARY", missing))
    if answer.verdict != "BREAKING" or failures != expected:
        raise ValueError(f"wrong breaking attribution for {missing}: {answer}")


def _project(root: Path, symbols: dict[str, str], backend: str) -> dict[str, Any]:
    root.mkdir(parents=True, exist_ok=True)
    # These are C declarations of *names* only. They do not model SDK types.
    header = root / "api.h"
    header.write_text(
        "".join(
            f"extern int {name};\n" if tag == "data" else f"void {name}(void);\n"
            for tag, name in symbols.items()
        )
    )
    old = _provider(root / "old", header, symbols, "old")
    clients = {tag: _freeze(old, header, tag, name) for tag, name in symbols.items()}

    def capture(binary: Path) -> Any:
        snap = snapshot(
            binary,
            [header],
            version=binary.parent.name,
            is_cxx=False,
            backend=backend,
            compiler="gcc",
            gcc_options="-std=c17",
            public_dump=True,
        )
        verify_release_evidence(snap, backend)
        return snap

    baseline = capture(old)
    cases = {}
    old_exits = {tag: _replay(client, old, None) for tag, client in clients.items()}
    for variant in ("control", *symbols):
        binary = _provider(root / variant, header, symbols, variant)
        missing = symbols.get(variant)
        if missing is None and binary.read_bytes() == old.read_bytes():
            raise ValueError("the private control must change the binary")
        exits = {
            tag: _replay(client, binary, missing if variant == tag else None)
            for tag, client in clients.items()
        }
        answer = CHECKER.judge(baseline, capture(binary))
        _check(answer, variant, missing)
        cases[variant] = {
            "withdrawn": missing,
            "client_exits": exits,
            "verdict": answer.verdict,
            "findings": [
                {"kind": f.kind, "symbol": f.symbol, "impact": f.impact}
                for f in answer.findings
            ],
        }
    return {"old_exits": old_exits, "cases": cases}


def _foreign(root: Path, backend: str, profiles: tuple[str, ...]) -> dict[str, Any]:
    if not profiles:
        return {}
    families = tuple(f"{language}_bridge" for language in profiles)
    receipt = c_abi_l2.run(root, backend, families)
    cases = cast(dict[str, Any], receipt["cases"])
    expected = {
        f"{family}/{variant}"
        for family in families
        for variant in ("old", *c_abi_l2.FAMILIES[family])
    }
    if cases.keys() != expected:
        raise ValueError("incomplete foreign-provider replay")
    # The shared C ABI runner stores (kind, subject) pairs as tuples.
    for case in cases.values():
        if "findings" in case:
            case["findings"] = [list(pair) for pair in case["findings"]]
    return cases


def run(
    out: Path, backend: str = "castxml", foreign: tuple[str, ...] = ()
) -> dict[str, Any]:
    out = out.resolve()
    receipt = out / "receipt.json"
    receipt.unlink(missing_ok=True)
    if not c_abi_l2.native_glibc_version():
        raise ValueError("requires glibc Linux x86-64 LP64")
    if backend not in ("castxml", "clang"):
        raise ValueError(f"unsupported backend {backend}")
    if len(foreign) != len(set(foreign)) or set(foreign) - set(FOREIGN):
        raise ValueError("expected distinct foreign profiles from fortran, go, rust")
    archive = recorded()
    projections = {
        "cpu": _project(out / "cpu", archive["cpu_mutants"], backend),
        "dpc": _project(out / "dpc", archive["dpc_minor_withdrawals"], backend),
    }
    cases = _foreign(out / "foreign", backend, foreign)
    exclusions = [
        "No fresh oneDAL SDK, SYCL execution, GPU or device ABI validation.",
        "Projected C export names test loader binding only, not SDK signatures or behavior.",
        "CPU obligations exclude unparsed headers and are not a checker recall metric.",
        *(
            f"Foreign provider not selected: {name}"
            for name in FOREIGN
            if name not in foreign
        ),
    ]
    clients = archive["clients"].values()
    report = {
        "schema_version": 1,
        "target": "linux-x86_64",
        "backend": backend,
        "recorded": archive,
        "fresh": {"projections": projections, "foreign": cases},
        "exclusions": exclusions,
        "summary": {
            "recorded_cpu_obligations": archive["cpu_matrix"][BASE][
                "present_obligations"
            ],
            "recorded_cpu_replays": sum(len(r["cpu_exits"]) for r in clients),
            "recorded_sycl_replays": sum(
                len(r["sycl_opencl_cpu_exits"]) for r in clients
            ),
            "projected_withdrawals": sum(
                row["withdrawn"] is not None
                for group in projections.values()
                for row in group["cases"].values()
            ),
            "projected_controls": len(projections),
            "foreign_profiles": sorted(foreign),
            "foreign_cases": sum(not case.endswith("/old") for case in cases),
        },
    }
    receipt.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--foreign", action="append", choices=FOREIGN, default=[])
    args = parser.parse_args()
    report = run(args.output, args.backend, tuple(args.foreign))
    print(json.dumps(report["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
