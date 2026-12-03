"""Freeze an ELF template import and independently replace its name and version."""

import itertools
import os
import subprocess

from abiforge.checkers.abicheck import CHECKER, snapshot
from abiforge.run.map_probe import run_probe


def import_controls(root, compiler, backend):
    """Freeze address imports so a kind swap never calls or reads the wrong type."""
    rows = []
    for variant in ("baseline", "hidden", "weak", "swap_kind"):
        path = root / variant
        path.mkdir()
        header = path / "imports.hpp"
        function, data = (
            ("data", "func") if variant == "swap_kind" else ("func", "data")
        )
        header.write_text(f'extern "C" int {function}();\nextern "C" int {data};\n')
        attr = {
            "hidden": '__attribute__((visibility("hidden")))',
            "weak": "__attribute__((weak))",
        }.get(variant, "")
        source = path / "imports.cc"
        source.write_text(
            f'extern "C" {{ {attr} int {function}() {{ return 5; }} {attr} int {data}=7; }}'
        )
        so = path / "libimports.so"
        subprocess.run(
            [compiler, "-shared", "-fPIC", "-s", source, "-o", so], check=True
        )
        snap = snapshot(
            so, [header], version="1", is_cxx=True, backend=backend, gcc_options=None
        )
        if variant == "baseline":
            baseline = snap
            for symbol in ("func", "data"):
                subprocess.run(
                    [
                        compiler,
                        "-fPIC",
                        "-x",
                        "c++",
                        "-",
                        "-L.",
                        "-limports",
                        "-o",
                        root / symbol,
                    ],
                    input=f'#include "imports.hpp"\nauto volatile addr = &{symbol}; int main() {{ return addr == nullptr; }}',
                    cwd=path,
                    text=True,
                    check=True,
                )
                imports = subprocess.check_output(
                    ["readelf", "--wide", "--dyn-syms", root / symbol], text=True
                )
                if not any(
                    line.split()[-2:] == ["UND", symbol]
                    for line in imports.splitlines()
                ):
                    raise ValueError(imports)
        exports = subprocess.check_output(
            ["readelf", "--wide", "--dyn-syms", so], text=True
        )
        for symbol in ("func", "data"):
            entries = [
                line.split()
                for line in exports.splitlines()
                if line.split()[-1:] == [symbol]
            ]
            expected = (
                []
                if variant == "hidden"
                else [
                    (
                        "FUNC" if symbol == function else "OBJECT",
                        "WEAK" if variant == "weak" else "GLOBAL",
                    )
                ]
            )
            if [(entry[3], entry[4]) for entry in entries] != expected:
                raise ValueError(exports)
            result = subprocess.run(
                [root / symbol],
                env={**os.environ, "LD_LIBRARY_PATH": str(path), "LC_ALL": "C"},
                capture_output=True,
                text=True,
                timeout=10,
            )
            if variant == "hidden":
                if (
                    result.returncode == 0
                    or f"undefined symbol: {symbol}" not in result.stderr
                ):
                    raise ValueError(result)
            elif result.returncode:
                raise ValueError(result)
        _judgement = CHECKER.judge(baseline, snap)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
        if (variant == "baseline") != (verdict == "NO_CHANGE"):
            raise ValueError((variant, verdict, findings))
        rows.append(
            dict(
                variant=variant,
                verdict=verdict,
                findings=sorted({(f.kind, f.symbol) for f in findings}),
            )
        )
    return rows


def measure(root, backend):
    compiler = os.environ.get("CXX", "g++")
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
            "template<class T> static int local(T x) { return x + 3; }\n"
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
                input='#include "api.hpp"\nint main(){return local(7)!=10 || sibling()!=5;}',
            )
        env = {**os.environ, "LD_LIBRARY_PATH": str(path), "LC_ALL": "C"}
        subprocess.run([root / "sibling"], env=env, check=True, timeout=10)
        trial = subprocess.run(
            [client], env=env, capture_output=True, text=True, timeout=10
        )
        _judgement = CHECKER.judge(baseline, snap)
        verdict, _, _, findings = (
            _judgement.verdict,
            _judgement.kinds,
            _judgement.disclosed,
            _judgement.findings,
        )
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
    return rows + import_controls(root, compiler, backend)


if __name__ == "__main__":
    run_probe(__doc__, measure, os.environ.get("CXX", "g++"))
