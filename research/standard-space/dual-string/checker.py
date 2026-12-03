"""Separate a tagged std::string import from an untagged representation mismatch."""

import os
import subprocess
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe

HERE = Path(__file__).resolve().parent
CLIENTS = {
    "name": 'int main(){return tagged("hello")!=5;}',
    # Copy the object representation at the frozen offset. The legacy
    # offset is in-bounds for both measured layouts; never invoke an old
    # string destructor or accessor on a foreign representation.
    "layout": "#include <cstring>\n#include <cstdio>\nint main(){"
    "const Envelope* p=envelope(); unsigned long word; "
    "std::memcpy(&word,reinterpret_cast<const char*>(p)+__builtin_offsetof(Envelope,marker),sizeof word);"
    'std::printf("%lu",word);}',
}


def measure(root, backend):
    rows = []
    for mode in (0, 1):
        path = root / str(mode)
        path.mkdir()
        so = path / "libstring.so"
        flag = f"-D_GLIBCXX_USE_CXX11_ABI={mode}"
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-O2",
                flag,
                "-s",
                "-shared",
                "-fPIC",
                HERE / "provider.cc",
                "-o",
                so,
            ],
            check=True,
        )
        current = snapshot(
            so,
            [HERE / "api.hpp"],
            version="1",
            is_cxx=True,
            backend=backend,
            gcc_options=flag,
        )
        if mode == 0:
            baseline = current
            for name, src in CLIENTS.items():
                subprocess.run(
                    [
                        "g++",
                        "-std=c++17",
                        flag,
                        "-I",
                        HERE,
                        "-x",
                        "c++",
                        "-",
                        "-L.",
                        "-lstring",
                        "-o",
                        root / name,
                    ],
                    input='#include "api.hpp"\n' + src,
                    text=True,
                    cwd=path,
                    check=True,
                )
        env = {**os.environ, "LC_ALL": "C", "LD_LIBRARY_PATH": str(path)}
        named = subprocess.run(
            [root / "name"], env=env, capture_output=True, text=True, timeout=10
        )
        value = subprocess.check_output(
            [root / "layout"], env=env, text=True, timeout=10
        )
        _judgement = CHECKER.judge(baseline, current)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        row = dict(
            mode=mode,
            tagged_exit=named.returncode,
            loader=named.stderr.replace(str(root), "WORK"),
            observed_word=value,
            verdict=verdict,
            findings=sorted({(f.kind, f.symbol) for f in findings}),
        )
        rows.append(row)
        if mode == 0:
            if named.returncode or value != "73" or verdict != "NO_CHANGE":
                raise ValueError(row)
        elif (
            not named.returncode
            or "_Z6taggedRKSs" not in named.stderr
            or value != "5"
            or "GLIBCXX_DUAL_ABI_CHANGED" not in {f.kind for f in findings}
        ):
            raise ValueError(row)
    return rows


if __name__ == "__main__":
    run_probe(__doc__, measure, "g++")
