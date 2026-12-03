"""Late-load TLS into existing threads, then check allocation, values and ELF kind."""

import subprocess
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe


def measure(root, backend):
    client = root / "client"
    subprocess.run(
        [
            "gcc",
            "-std=gnu17",
            "-pthread",
            Path(__file__).with_name("client.c"),
            "-ldl",
            "-o",
            client,
        ],
        check=True,
    )
    rows = []
    for stage, model in (
        ("baseline", "global-dynamic"),
        ("initial-exec", "initial-exec"),
        ("shared", ""),
    ):
        path = root / stage
        path.mkdir()
        so = path / "libtls.so"
        header = path / "api.h"
        storage = "_Thread_local " if model else ""
        header.write_text(f"extern {storage}int slot;\nint* address(void);\n")
        subprocess.run(
            [
                "gcc",
                "-std=c17",
                "-shared",
                "-s",
                "-fPIC",
                *([f"-ftls-model={model}"] if model else []),
                "-x",
                "c",
                "-",
                "-o",
                so,
            ],
            cwd=path,
            input='#include "api.h"\n'
            + storage
            + "int slot=7; int* address(void){ return &slot; }",
            text=True,
            check=True,
        )
        relocs = subprocess.check_output(["readelf", "-Wr", so], text=True)
        reloc = {
            "global-dynamic": "R_X86_64_DTPMOD64",
            "initial-exec": "R_X86_64_TPOFF64",
            "": "R_X86_64_GLOB_DAT",
        }[model]
        if not any(reloc in line and " slot " in line for line in relocs.splitlines()):
            raise ValueError(relocs)
        observed = subprocess.check_output([client, so], text=True, timeout=10)
        current = snapshot(
            so, [header], version="1", is_cxx=False, backend=backend, gcc_options=None
        )
        if stage == "baseline":
            baseline = current
        _judgement = CHECKER.judge(baseline, current)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        row = dict(
            stage=stage,
            actual=observed,
            relocation=reloc,
            verdict=verdict,
            findings=sorted({(f.kind, f.symbol) for f in findings}),
        )
        rows.append(row)
        if observed != ("1 731 747" if model else "0 747 747"):
            raise ValueError(row)
        if stage == "shared" and verdict != "BREAKING":
            raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, "gcc")
