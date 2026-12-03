"""Replace one transitive versioned dependency under older and newer runtime floors."""

import os
import subprocess

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe


def library(path, name, source, flags=()):
    subprocess.run(
        [
            "gcc",
            "-shared",
            "-s",
            "-fPIC",
            "-x",
            "c",
            "-",
            *flags,
            "-Wl,-soname," + name,
            "-o",
            path / name,
        ],
        cwd=path,
        input=source,
        text=True,
        check=True,
    )


def measure(root, backend):
    host = root / "host"
    host.mkdir()
    rows = []
    for runtime in ("old", "new"):
        path = root / runtime
        path.mkdir()
        # The newer runtime retains the old API/version and adds API_2.
        versions = "API_1 { global: first; local: *; };"
        if runtime == "new":
            versions += " API_2 { global: second; } API_1;"
        (path / "versions").write_text(versions)
        library(
            path,
            "libruntime.so",
            "int first(void){return 17;} int second(void){return 29;}",
            ["-Wl,--version-script=versions"],
        )
    for stage, func in (("old", "first"), ("new", "second")):
        path = root / ("mid-" + stage)
        path.mkdir()
        header = path / "api.h"
        header.write_text("int middle(void);")
        library(
            path,
            "libmid.so",
            f"extern int {func}(void); int middle(void){{return {func}();}}",
            ["-L", root / stage, "-lruntime"],
        )
        if stage == "old":
            library(
                host,
                "libapi.so",
                "extern int middle(void); int call(void){return middle();}",
                ["-L", path, "-lmid"],
            )
            subprocess.run(
                [
                    "gcc",
                    "-x",
                    "c",
                    "-",
                    "-L",
                    host,
                    "-lapi",
                    "-Wl,--allow-shlib-undefined",
                    "-o",
                    host / "client",
                ],
                input="#include <stdio.h>\nint call(void);"
                'int main(void){printf("%d",call());}',
                text=True,
                check=True,
            )
        current = snapshot(
            path / "libmid.so",
            [header],
            version="1",
            is_cxx=False,
            backend=backend,
            gcc_options=None,
        )
        if stage == "old":
            baseline = current
        _judgement = CHECKER.judge(baseline, current)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        for runtime in ("old", "new", "missing"):
            env = {
                **os.environ,
                "LC_ALL": "C",
                "LD_LIBRARY_PATH": os.pathsep.join(
                    map(str, (host, path, root / runtime))
                ),
            }
            trial = subprocess.run(
                [host / "client"], env=env, capture_output=True, text=True, timeout=10
            )
            if runtime == "missing":
                valid = (
                    trial.returncode != 0
                    and "libruntime.so" in trial.stderr
                    and "cannot open" in trial.stderr
                )
            elif stage == "new" and runtime == "old":
                valid = (
                    trial.returncode != 0
                    and "API_2" in trial.stderr
                    and "not found" in trial.stderr
                )
            else:
                valid = trial.returncode == 0 and trial.stdout == (
                    "17" if stage == "old" else "29"
                )
            row = dict(
                library=stage,
                runtime=runtime,
                exit=trial.returncode,
                stdout=trial.stdout,
                stderr=trial.stderr.replace(str(root), "WORK"),
                verdict=verdict,
                findings=sorted({(f.kind, f.symbol) for f in findings}),
            )
            rows.append(row)
            if not valid or stage == "old" and verdict != "NO_CHANGE":
                raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, "gcc")
