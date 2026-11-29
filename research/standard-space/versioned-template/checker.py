"""Freeze an ELF template import and independently replace its name and version."""

import argparse
import itertools
import json
import os
import subprocess
import tempfile
from pathlib import Path

from abiforge.checkers.abicheck import judged, snapshot


def compare(root, backend, compiler):
    rows = []
    client = root / "client"
    for rename, reversion in itertools.product((False, True), repeat=2):
        path = root / f"{int(rename)}{int(reversion)}"
        path.mkdir()
        name = "second" if rename else "first"
        version = "VER_2" if reversion else "VER_1"
        header = path / "api.hpp"
        header.write_text(
            f"template<class T> int {name}(T);\n"
            f"extern template int {name}(int);\n"
            'extern "C" int sibling();\n'
        )
        (path / "api.cc").write_text(
            '#include "api.hpp"\n'
            + f"template<class T> int {name}(T x) {{ return x + 3; }}\n"
            f"template int {name}(int);\n" + 'extern "C" int sibling(){return 5;}'
        )
        (path / "versions").write_text(
            "BASE { global: sibling; };\n"
            + f"{version} {{ global: _Z*; local: *; }} BASE;\n"
        )
        so = path / "libcase.so"
        subprocess.run(
            [
                compiler,
                "-std=c++17",
                "-shared",
                "-fPIC",
                "-s",
                "api.cc",
                "-Wl,--version-script=versions",
                "-o",
                so,
            ],
            cwd=path,
            check=True,
        )
        snap = snapshot(
            so, [header], version="1", is_cxx=True, backend=backend, gcc_options=None
        )
        if not rename and not reversion:
            baseline = snap
            subprocess.run(
                [
                    compiler,
                    "-std=c++17",
                    "-x",
                    "c++",
                    "-",
                    "-L.",
                    "-lcase",
                    "-Wl,-z,now",
                    "-o",
                    client,
                ],
                cwd=path,
                text=True,
                check=True,
                input='#include "api.hpp"\nint main(){return first(7)+sibling()!=15;}',
            )
            imports = subprocess.check_output(
                ["readelf", "--dyn-syms", "--wide", client], text=True
            )
            if "_Z5firstIiEiT_@VER_1" not in imports or "sibling@BASE" not in imports:
                raise ValueError(imports)
            subprocess.run(
                [compiler, "-x", "c++", "-", "-L.", "-lcase", "-o", root / "sibling"],
                cwd=path,
                text=True,
                check=True,
                input='extern "C" int sibling(); int main(){return sibling()!=5;}',
            )
        env = {**os.environ, "LD_LIBRARY_PATH": str(path), "LC_ALL": "C"}
        subprocess.run([root / "sibling"], env=env, check=True, timeout=10)
        trial = subprocess.run(
            [client], env=env, capture_output=True, text=True, timeout=10
        )
        verdict, _, _, findings = judged(baseline, snap)
        failure = "version" if reversion else "name" if rename else "none"
        valid = (
            trial.returncode == 0
            if failure == "none"
            else trial.returncode != 0
            and (
                "VER_1" in trial.stderr
                and (
                    "not found" in trial.stderr
                    if reversion
                    else "_Z5firstIiEiT_" in trial.stderr
                )
            )
        )
        row = dict(
            rename=rename,
            reversion=reversion,
            expected=failure,
            exit=trial.returncode,
            loader=trial.stderr.replace(str(root), "WORK"),
            verdict=verdict,
            findings=sorted({(f.kind, f.symbol) for f in findings}),
        )
        rows.append(row)
        if not valid or verdict != ("NO_CHANGE" if failure == "none" else "BREAKING"):
            raise ValueError(row)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        rows = compare(Path(tmp), args.backend, os.environ.get("CXX", "g++"))
    args.output.write_text(json.dumps(rows, indent=2) + "\n")
