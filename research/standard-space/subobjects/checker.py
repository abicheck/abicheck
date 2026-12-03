"""Secondary and virtual base receivers, tail padding and deleting thunks."""

import os
import subprocess
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe

HERE = Path(__file__).resolve().parent


def measure(root, backend):
    cc = os.environ.get("CXX", "g++")
    rows = []
    for stage, bases, count, expected in (
        ("baseline", "Left, Right, Empty, Tail", 1, "1 1 1 1 1 1 12 12"),
        ("tail", "Left, Right, Empty, Tail", 2, "1 1 1 1 0 1 12 12"),
        ("wide-tail", "Left, Right, Empty, Tail", 9, "1 1 1 1 0 1 12 12"),
        ("swap", "Right, Left, Empty, Tail", 1, "0 1 1 1 1 1 12 12"),
    ):
        path = root / stage
        path.mkdir()
        hdr = path / "api.hpp"
        hdr.write_text(
            (HERE / "api.hpp")
            .read_text()
            .replace("COUNT", str(count))
            .replace("BASES", bases)
        )
        # The source includes the generated header even when the checkout
        # contains the unexpanded template beside the original source.
        src = path / "lib.cc"
        src.write_text((HERE / "provider.cc").read_text())
        so = path / "libsub.so"
        subprocess.run(
            [cc, "-std=c++17", "-shared", "-s", "-fPIC", src, "-o", so], check=True
        )
        current = snapshot(
            so, [hdr], version="1", is_cxx=True, backend=backend, gcc_options=None
        )
        if stage == "baseline":
            baseline = current
            subprocess.run(
                [
                    cc,
                    "-std=c++17",
                    "-x",
                    "c++",
                    "-",
                    "-L.",
                    "-lsub",
                    "-o",
                    root / "client",
                ],
                input=(HERE / "client.cc").read_text(),
                text=True,
                cwd=path,
                check=True,
            )
        actual = subprocess.check_output(
            [root / "client"],
            timeout=10,
            text=True,
            env={**os.environ, "LD_LIBRARY_PATH": str(path)},
        )
        _judgement = CHECKER.judge(baseline, current)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        row = dict(
            stage=stage,
            actual=actual,
            expected=expected,
            verdict=verdict,
            findings=sorted({(f.kind, f.symbol) for f in findings}),
        )
        rows.append(row)
        if actual != expected or verdict != (
            "NO_CHANGE" if stage == "baseline" else "BREAKING"
        ):
            raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, os.environ.get("CXX", "g++"))
