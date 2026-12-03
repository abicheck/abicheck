"""Guard retry and teardown across independently linked consumers of an inline static."""

import os
import subprocess
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe

HEADER = """
extern "C" int attempt();
extern "C" void finish();
struct Local {
    int value;
    Local() : value(attempt()) { if (value == 1) throw 1; }
    ~Local(){ finish(); }
};
ATTR inline __attribute__((noinline)) int* shared() {
    static Local one;
    return &one.value;
}
extern "C" int* provider();
extern "C" int* from_plugin();
"""


def measure(root, backend):
    cc = os.environ.get("CXX", "g++")
    rows = []
    for stage, attr in (
        ("baseline", ""),
        ("control", ""),
        ("isolated", '__attribute__((visibility("hidden")))'),
    ):
        path = root / stage
        path.mkdir()
        header = path / "api.hpp"
        header.write_text(HEADER.replace("ATTR", attr))
        control = (
            "static volatile int marker; (void)marker;" if stage == "control" else ""
        )
        so = path / "libcase.so"
        subprocess.run(
            [
                cc,
                "-std=c++17",
                "-O0",
                "-shared",
                "-s",
                "-fPIC",
                "-x",
                "c++",
                "-",
                "-o",
                so,
            ],
            cwd=path,
            text=True,
            check=True,
            input='#include "api.hpp"\nextern "C" int* provider(){'
            + control
            + "return shared(); }",
        )
        snap = snapshot(
            so, [header], version="1", is_cxx=True, backend=backend, gcc_options=None
        )
        if stage == "baseline":
            baseline = snap
            # The old plugin and executable are reused for every replacement.
            subprocess.run(
                [
                    cc,
                    "-std=c++17",
                    "-shared",
                    "-fPIC",
                    "-x",
                    "c++",
                    "-",
                    "-o",
                    root / "libplugin.so",
                ],
                cwd=path,
                text=True,
                check=True,
                input='#include "api.hpp"\nextern "C" int* from_plugin(){return shared();}',
            )
            subprocess.run(
                [
                    cc,
                    "-std=c++17",
                    "-I",
                    path,
                    Path(__file__).with_name("client.cc"),
                    "-L.",
                    "-lcase",
                    "-L",
                    root,
                    "-lplugin",
                    "-rdynamic",
                    "-o",
                    root / "client",
                ],
                cwd=path,
                check=True,
            )
        actual = subprocess.check_output(
            [root / "client"],
            timeout=10,
            text=True,
            env={
                **os.environ,
                "LD_LIBRARY_PATH": os.pathsep.join(map(str, (path, root))),
            },
        )
        expected = "ARAA0DD" if stage == "isolated" else "ARA1D"
        _judgement = CHECKER.judge(baseline, snap)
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
        if verdict not in (
            {"BREAKING"} if stage == "isolated" else {"NO_CHANGE", "COMPATIBLE"}
        ):
            raise ValueError(row)
        if actual != expected:
            raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, os.environ.get("CXX", "g++"))
