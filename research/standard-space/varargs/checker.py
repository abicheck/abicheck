"""Observe enum promotions and variadic register/overflow paths across a callback."""

import os
import subprocess

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe

CLIENT = """
#include <cstdarg>
#include <cstdio>
#include "api.hpp"
static void read_args(int wide, int pressure, ...) {
    va_list ap;
    va_start(ap, pressure);
    bool sentinels=true;
    for(int i=0;i<pressure;++i) {
        sentinels &= va_arg(ap,int)==100+i;
        sentinels &= va_arg(ap,double)==200+i;
    }
    long long value;
    if (wide) value=static_cast<long long>(va_arg(ap,long));
    else value=va_arg(ap,int);
    int after=va_arg(ap,int);
    double fp=va_arg(ap,double);
    va_end(ap);
    std::printf("%lld/%d/%d ",value,after,sentinels && fp==19.);
}
int main(){ send(read_args); }
"""


def measure(root, backend):
    rows = []
    for mode, underlying in (
        ("narrow", "signed char"),
        ("promoted", "short"),
        ("wide", "long"),
    ):
        path = root / mode
        path.mkdir()
        hdr = path / "api.hpp"
        # Negative enumerators remain signed on both sides. The wide value
        # distinguishes sign/width at the boundary from transport location.
        wide = mode == "wide"
        hdr.write_text(
            f"enum Value : {underlying} {{ sample = {-(1 << 34) if wide else -7} }};\n"
            'using Read=void (*)(int,int,...); extern "C" void send(Read);\n'
            'extern "C" Value value();'
        )
        calls = []
        for pressure in (0, 9):
            prefix = [
                word for i in range(pressure) for word in (str(100 + i), f"{200 + i}.0")
            ]
            # Explicit conversion gives the corresponding integral promotion
            # even for a fixed enumeration whose underlying type is long.
            calls.append(
                "read("
                + ",".join(
                    [str(int(wide)), str(pressure), *prefix, "+value()", "17", "19.0"]
                )
                + ");"
            )
        src = (
            '#include "api.hpp"\nValue value(){return sample;} void send(Read read){'
            + "".join(calls)
            + "}"
        )
        so = path / "libargs.so"
        subprocess.run(
            ["g++", "-std=c++17", "-shared", "-s", "-fPIC", "-x", "c++", "-", "-o", so],
            cwd=path,
            input=src,
            text=True,
            check=True,
        )
        current = snapshot(
            so, [hdr], version="1", is_cxx=True, backend=backend, gcc_options=None
        )
        if mode == "narrow":
            baseline = current
            subprocess.run(
                [
                    "g++",
                    "-std=c++17",
                    "-x",
                    "c++",
                    "-",
                    "-L.",
                    "-largs",
                    "-o",
                    root / "client",
                ],
                cwd=path,
                input=CLIENT,
                text=True,
                check=True,
            )
        actual = subprocess.check_output(
            [root / "client"],
            text=True,
            timeout=10,
            env={**os.environ, "LD_LIBRARY_PATH": str(path)},
        ).strip()
        expected = " ".join([f"{-(1 << 34) if wide else -7}/17/1"] * 2)
        _judgement = CHECKER.judge(baseline, current)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        row = dict(
            mode=mode,
            actual=actual,
            expected=expected,
            verdict=verdict,
            findings=sorted({(f.kind, f.symbol) for f in findings}),
        )
        rows.append(row)
        if actual != expected or verdict != (
            "NO_CHANGE" if mode == "narrow" else "BREAKING"
        ):
            raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, "g++")
