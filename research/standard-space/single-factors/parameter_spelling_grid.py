"""Replay a scoped C++23 source-API and frozen-import equivalence on GCC 14.2."""

import argparse
import csv
import itertools
import os
import subprocess
import tempfile
from pathlib import Path

TYPES = (
    ("int", "signed", "signed int", "int signed"),
    ("unsigned", "unsigned int", "int unsigned"),
)
FLAGS = (
    "",
    "-fdiagnostics-column-origin=0",
    "-fdiagnostics-column-unit=byte",
    "-fdiagnostics-column-unit=display",
    "-fdiagnostics-show-location=once",
    "-fdiagnostics-show-location=every-line",
)


def cases(family):
    if family == "scalar":
        return [
            [
                qualifier + spelling + name
                for spelling, qualifier, name in itertools.product(
                    group, ("", "const "), ("", " arg")
                )
            ]
            for group in TYPES
        ]
    if family == "array":
        return [
            ["int *", "int *const", "int a[]", "int a[3]", "int a[17]"],
            ["const int *", "const int a[3]"],
            ["int (&)[3]"],
        ]
    if family == "indirect":
        return [
            ["int **", "int **const", "int *p[]"],
            ["int *const *", "int *const p[]"],
            ["const int **", "const int *p[]"],
        ]
    if family == "matrix":
        return [
            ["int (*)[3]", "int a[][3]", "int a[17][3]"],
            ["int (*)[4]", "int a[][4]", "int a[17][4]"],
        ]
    if family == "exception":
        return [
            ["int (*)(int)", "int callback(int) noexcept(false)"],
            ["int (*)(int) noexcept", "int callback(int) noexcept(true)"],
        ]
    return [
        ["int (*)(int)", "int callback(int)", "int (*const callback)(int)"],
        ["int (*)(long)", "int callback(long)"],
    ]


def replay(root, compact, family):
    cc = ["g++", "-std=c++23", "-O2", "-g0"]

    def run(args, **kwargs):
        return subprocess.run(args, cwd=root, capture_output=True, text=True, **kwargs)

    provider = root / "provider.cc"
    groups = cases(family)
    old = groups[0][0]
    argument = "7" if family == "scalar" else "nullptr"
    (root / "client.cc").write_text(
        f'#include "api.hpp"\nint (*p)({old})=&probe; '
        f"int main(){{return p({argument})!=7;}}\n"
    )
    header = root / "api.hpp"
    header.write_text(f"int probe({old});\n")
    definition = '#include "api.hpp"\nint probe(%s){return 7;}\n'
    provider.write_text(definition % old)
    build = [*cc, "-shared", "-fPIC", "provider.cc", "-o", "libprobe.so"]
    run(build, check=True)
    run([*cc, "client.cc", "-L.", "-lprobe", "-o", "client"], check=True)
    imports = run(["nm", "-D", "-u", "client"], check=True).stdout.split()
    (imported,) = [symbol for symbol in imports if symbol.startswith("_Z5probe")]
    for spellings in groups:
        canonical = spellings[0]
        provider.write_text(definition % canonical)
        reference = None
        for parameter, flag in itertools.product(spellings, FLAGS):
            header.write_text(f"int probe({parameter});\n")
            flags = [flag] if flag else []
            run([*build, *flags], check=True)
            binary = (root / "libprobe.so").read_bytes()
            if reference is None:
                reference = binary
            elif binary != reference:
                raise ValueError((parameter, flag, "provider bytes differ"))
            source = run([*cc, *flags, "-fsyntax-only", "client.cc"])
            frozen = run(
                ["./client"],
                env={**os.environ, "LD_LIBRARY_PATH": ".", "LD_BIND_NOW": "1"},
            )
            compatible = canonical == old
            if (
                (source.returncode == 0) != compatible
                or (frozen.returncode == 0) != compatible
                or (not compatible and imported not in frozen.stderr)
            ):
                raise ValueError((parameter, flag, source.stderr, frozen.stderr))
            yield canonical, parameter, flag, source.returncode, frozen.returncode
            if compact:
                break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--family",
        choices=("scalar", "array", "function", "matrix", "exception", "indirect"),
        default="scalar",
    )
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    profile = [
        subprocess.check_output(["g++", option], text=True).strip()
        for option in ("-dumpmachine", "-dumpfullversion")
    ]
    if profile != ["x86_64-linux-gnu", "14.2.0"]:
        parser.error("requires x86_64-linux-gnu GCC 14.2.0")
    with tempfile.TemporaryDirectory() as tmp, args.output.open("w", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(
            ("canonical", "parameter", "flag", "source_exit", "loader_exit")
        )
        writer.writerows(replay(Path(tmp), args.compact, args.family))
