"""Run the map's frozen member-pointer probes against the same artifacts as L2."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from probe import CXX, replay

from abiforge.checkers.abicheck import CHECKER, snapshot


def measure(root, backend):
    rows = []
    baseline = None

    def compare(label, path, expected, actual):
        nonlocal baseline
        current = snapshot(
            path / "libprobe.so",
            [path / "api.hpp"],
            version="1",
            is_cxx=True,
            backend=backend,
            gcc_options=None,
        )
        if label == "baseline":
            baseline = current
        _judgement = CHECKER.judge(baseline, current)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        required = set()
        if label in ("fields", "both"):
            required.add(("TYPE_FIELD_OFFSET_CHANGED", "Record"))
        if label in ("slots", "both"):
            required.add(("TYPE_VTABLE_CHANGED", "Record"))
        if label == "receiver":
            required.add(("BASE_CLASS_POSITION_CHANGED", "Both"))
        observed = {(f.kind, f.symbol) for f in findings}
        valid = (
            verdict == "BREAKING" and required <= observed
            if required
            else verdict in ("NO_CHANGE", "COMPATIBLE")
            and not any(f.impact == "BREAKING" for f in findings)
        )
        rows.append(
            dict(
                case=label,
                expected=expected,
                actual=actual,
                verdict=verdict,
                findings=sorted(observed),
                match=valid,
            )
        )

    replay(root, observe=compare)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        rows = measure(Path(temp), args.backend)
    args.output.write_text(
        json.dumps(
            dict(
                rows=rows,
                backend=args.backend,
                compiler=subprocess.check_output(
                    [CXX, "--version"], text=True
                ).splitlines()[0],
            ),
            indent=2,
        )
        + "\n"
    )
    if not all(row["match"] for row in rows):
        raise SystemExit("member-pointer scanner mismatch, see output")
