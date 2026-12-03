"""Compare stripped providers after observing guard and TLS identity across DSOs."""

import os
import subprocess
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe


def measure(root, backend):
    work = root / "providers"
    observations = subprocess.check_output(
        ["bash", Path(__file__).with_name("replay.sh"), work], text=True
    )
    header = work / "api.hpp"
    header.write_text('extern "C" int *static_b(), *tls_b();\n')
    rows = []
    for line in observations.splitlines():
        lane, *values = line.split()
        snap = snapshot(
            work / lane / "libb.so",
            [header],
            version="1",
            is_cxx=True,
            backend=backend,
            gcc_options=None,
        )
        if lane == "baseline":
            baseline = snap
        _judgement = CHECKER.judge(baseline, snap)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        symbols = {
            line.split()[-1]
            for line in subprocess.check_output(
                ["nm", "-D", "--defined-only", work / lane / "libb.so"], text=True
            ).splitlines()
            if line.split()
        }
        storage = {
            "_ZGVZ13shared_staticvE5value",
            "_ZZ13shared_staticvE5value",
            "tls_value",
        }
        exported = storage & symbols
        if exported != (set() if lane == "private" else storage):
            raise ValueError((lane, exported))
        if lane == "baseline" and verdict != "NO_CHANGE":
            raise ValueError(verdict)
        if lane == "private":
            required = {
                ("VAR_REMOVED_ELF_ONLY", name)
                for name in ("_ZZ13shared_staticvE5value", "tls_value")
            }
            if verdict != "BREAKING" or not required <= {
                (f.kind, f.symbol) for f in findings
            }:
                raise ValueError(findings)
        rows.append(
            dict(
                lane=lane,
                exported_storage=sorted(exported),
                observations=list(map(int, values)),
                verdict=verdict,
                findings=sorted({(f.kind, f.symbol) for f in findings}),
            )
        )
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, os.environ.get("CXX", "g++"))
