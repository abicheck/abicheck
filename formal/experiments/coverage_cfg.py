# SPDX-License-Identifier: Apache-2.0
"""Independent C17/C++17 experiments for the eight SourceProjection.cfg examples.

python3 -B -m formal.experiments.coverage_cfg --out NEW_DIRECTORY

No arbitrary input is compiled. The link to Lean environments is a manual
fixture correspondence. The generated Lean certificate checks observed
outcomes against all eight environments, not C/C++ elaboration or the compiler.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

BASE = """struct Inner { int n; };
struct Config { struct Inner inner; int other; };
static const struct Config cfg = { { 7 }, 11 };
"""
SHADOW = "const struct Config cfg = { { 8 }, 11 };"
CASES = {
    "cfgOld": (BASE, ""),
    "cfgAbsent": ("", ""),
    "cfgScalar": ("static const int cfg = 7;\n", ""),
    "cfgMissing": (BASE.replace("int n;", "int absent;"), ""),
    "cfgAggregate": (
        "struct Leaf { int x; };\n"
        + BASE.replace("int n;", "struct Leaf n;").replace("{ 7 }", "{ { 7 } }"),
        "",
    ),
    "cfgChanged": (BASE.replace("{ 7 }", "{ 8 }"), ""),
    "cfgControl": (BASE.replace("11", "19"), ""),
    "cfgShadow": (BASE, SHADOW),
}
CLIENT = """#include "config.h"
int main(void) {
    LOCAL
    return cfg.inner.n;
}
"""
BUILDS = {"gcc": ("gcc", "g++"), "clang": ("clang", "clang++")}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def run(cmd: list[str], path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=path,
        text=True,
        capture_output=True,
        timeout=30,
        env=dict(os.environ, LC_ALL="C"),
    )


def measure(cc: str, std: str, out: Path) -> dict:
    out.mkdir(parents=True)
    src = "client.c" if std == "c17" else "client.cpp"
    flags = [f"-std={std}", "-pedantic-errors", "-O0"]
    results = {}
    for name, (header, local) in CASES.items():
        # Keep the client's source fixed, including the hook for local declarations.
        # Only the header changes. In the last case it supplies a shadowing declaration.
        include = header + "#define LOCAL " + local + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp)
            (cwd / "config.h").write_text(include)
            (cwd / src).write_text(CLIENT)
            build = run([cc, *flags, src, "-o", "client"], cwd)
            result = None
            if build.returncode == 0:
                result = run(["./client"], cwd).returncode
                if not 0 <= result < 128:
                    raise ValueError((name, result))
            elif (
                build.returncode != 1
                or "error:" not in build.stderr
                or "client." not in build.stderr
            ):
                raise ValueError((name, build.stderr))
            (out / f"{name}.log").write_text(build.stderr)
            results[name] = dict(
                header_sha256=sha(include.encode()),
                status=build.returncode,
                returned=result,
            )
    return dict(
        compiler=run([cc, "--version"], out).stdout.splitlines()[0],
        flags=flags,
        results=results,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    (out / "client.txt").write_text(CLIENT)
    for name, (header, local) in CASES.items():
        (out / f"{name}.h").write_text(header + "#define LOCAL " + local + "\n")
    groups = {
        f"{family}/{std}": measure(cc, std, out / family / std)
        for family, drivers in BUILDS.items()
        for std, cc in zip(("c17", "c++17"), drivers, strict=True)
    }
    (out / "results.json").write_text(json.dumps(groups, indent=2) + "\n")
    names = ", ".join(CASES)
    lines = [
        "/- SPDX-License-Identifier: Apache-2.0 -/",
        "import AbiLean.CoverageSource",
        "namespace AbiLean.CoverageCfg",
        "open SourceProjection",
        "def inputs := [" + names + "]",
    ]
    for i, (build, record) in enumerate(groups.items()):
        values = [v["returned"] for v in record["results"].values()]
        obs = ", ".join("none" if n is None else f"some {n}" for n in values)
        lines.extend(
            [
                f"-- {build}",
                f"theorem group{i} : inputs.map (fun e => SourceProjection.read e cfgUse) =",
                f"    [{obs}] := by decide +kernel",
                f"#print axioms group{i}",
            ]
        )
        print(build, values)
    lines.extend(["#print axioms cfg_examples", "end AbiLean.CoverageCfg"])
    (out / "CoverageCfg.lean").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
