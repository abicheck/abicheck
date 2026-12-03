"""Probe nested union extent, enclosing offsets, padding and unchanged siblings."""

import os
import subprocess

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe


def measure(root, backend):
    rows = []
    for width in (1, 2, 4, 5, 8, 9):
        path = root / str(width)
        path.mkdir()
        header = path / "api.h"
        header.write_text(
            f"union Inner {{ unsigned char data[{width}]; unsigned tag; }};\n"
            "struct Middle { union Inner value; unsigned marker; };\n"
            "struct Outer { struct Middle nested; unsigned final; };\n"
            "struct Outer* get(void);\n"
        )
        # All storage is zero-initialized. A grown union leaves zero at the
        # old marker offset. The old outer offset can coincide with the new
        # inner marker. Both observations remain inside the supplied object.
        so = path / "libnested.so"
        subprocess.run(
            ["gcc", "-std=c17", "-shared", "-s", "-fPIC", "-x", "c", "-", "-o", so],
            cwd=path,
            check=True,
            text=True,
            input='#include "api.h"\nstatic struct Outer obj={.nested={{.tag=11},29},.final=47};'
            "struct Outer* get(void){return &obj;}",
        )
        snap = snapshot(
            so, [header], version="1", is_cxx=False, backend=backend, gcc_options=None
        )
        if width == 1:
            baseline = snap
            subprocess.run(
                [
                    "gcc",
                    "-std=c17",
                    "-x",
                    "c",
                    "-",
                    "-L.",
                    "-lnested",
                    "-o",
                    root / "client",
                ],
                cwd=path,
                check=True,
                text=True,
                input='#include "api.h"\n#include <stdio.h>\n'
                'int main(void){struct Outer* p=get(); printf("%u %u %u",'
                "p->nested.value.tag,p->nested.marker,p->final);}",
            )
        actual = subprocess.check_output(
            [root / "client"],
            timeout=10,
            text=True,
            env={**os.environ, "LD_LIBRARY_PATH": str(path)},
        )
        expected = "11 29 47" if width <= 4 else "11 0 29" if width <= 8 else "11 0 0"
        _judgement = CHECKER.judge(baseline, snap)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        observed = {(f.kind, f.symbol) for f in findings}
        row = dict(
            width=width,
            expected=expected,
            actual=actual,
            verdict=verdict,
            findings=sorted(observed),
        )
        rows.append(row)
        if expected != actual:
            raise ValueError(row)
        if width > 4 and (
            verdict != "BREAKING" or ("TYPE_SIZE_CHANGED", "Outer") not in observed
        ):
            raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, "gcc")
