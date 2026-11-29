"""Cross-DSO array deletion, observed cookie count, stride and release address."""

import argparse
import json
import os
import subprocess
import tempfile
from pathlib import Path

from abiforge.checkers.abicheck import judged, snapshot

HERE = Path(__file__).resolve().parent


def measure(root, backend, cxx):
    rows = []
    for stage, words, opt in (
        ("baseline", 1, "-O0"),
        ("optimized", 1, "-O2"),
        ("grown", 2, "-O0"),
    ):
        path = root / stage
        path.mkdir()
        header = path / "api.hpp"
        header.write_text(
            "#include <stddef.h>\nstruct Item { long data["
            + str(words)
            + "]; ~Item(); static void* operator new[](size_t);"
            'static void operator delete[](void*) noexcept; };\nextern "C" Item* make();'
        )
        so = path / "libitem.so"
        subprocess.run(
            [
                cxx,
                "-std=c++17",
                opt,
                "-s",
                "-fPIC",
                "-shared",
                "-I",
                path,
                HERE / "provider.cc",
                "-o",
                so,
            ],
            check=True,
        )
        current = snapshot(
            so, [header], version="1", is_cxx=True, backend=backend, gcc_options=None
        )
        # The matched executable supplies the provider's destructor-address
        # oracle. Old -> larger keeps every observed address inside storage.
        client = path / "client"
        subprocess.run(
            [cxx, "-std=c++17", "-x", "c++", "-", "-L.", "-litem", "-o", client],
            cwd=path,
            input='#include "api.hpp"\nint main(){ delete[] make(); }',
            text=True,
            check=True,
        )
        if stage == "baseline":
            baseline = current
            frozen = client
        env = {**os.environ, "LD_LIBRARY_PATH": str(path)}
        actual = subprocess.check_output([frozen], env=env, text=True)
        control = subprocess.check_output([client], env=env, text=True)
        verdict, _, _, findings = judged(baseline, current)
        observed = {(f.kind, f.symbol) for f in findings}
        row = dict(
            stage=stage,
            frozen=actual,
            matched=control,
            verdict=verdict,
            findings=sorted(observed),
        )
        rows.append(row)
        if actual != "3 16 8 0 1" or control != f"3 {16 * words} {8 * words} 0 1":
            raise ValueError(row)
        if stage == "grown":
            if verdict != "BREAKING" or ("TYPE_SIZE_CHANGED", "Item") not in observed:
                raise ValueError(row)
        elif verdict != "NO_CHANGE":
            raise ValueError(row)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        rows = measure(Path(tmp), args.backend, os.environ.get("CXX", "g++"))
    args.output.write_text(json.dumps(rows, indent=2) + "\n")
