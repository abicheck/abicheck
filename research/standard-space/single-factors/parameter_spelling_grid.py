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


FAMILIES = (
    "scalar",
    "array",
    "function",
    "matrix",
    "exception",
    "indirect",
    "reference",
    "member",
    "method",
)


def cases(family):
    qualifiers = ("", "const ", "volatile ", "const volatile ")
    if family == "reference":
        return [
            [f"{cv}int {ref}", f"signed int {cv}{ref} arg"]
            for cv, ref in itertools.product(qualifiers, ("&", "&&"))
        ]
    if family == "member":
        return [
            [f"{cv}int {owner}::*", f"int {cv}{owner}::*const arg"]
            for owner, cv in itertools.product(("A", "B"), ("", "const "))
        ]
    if family == "method":
        groups = []
        for owner, cv, ref, throws in itertools.product(
            ("A", "B"), qualifiers, ("", "&", "&&"), (True, False)
        ):
            suffix = f"{cv}{ref}".strip()
            canonical = f"int ({owner}::*)(int) {suffix}" + (
                "" if throws else " noexcept"
            )
            alias = f"int ({owner}::*const arg)(signed) {suffix} noexcept({str(not throws).lower()})"
            groups.append([canonical.strip(), alias])
        return groups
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
        ["int (*)(int, ...)", "int callback(signed, ...)"],
        ["int (*)(...)", "int (*const callback)(...)"],
    ]


def replay(root, compact, family, outcomes=False):
    cc = ["g++", "-std=c++23", "-O2", "-g0"]

    def run(args, **kwargs):
        return subprocess.run(args, cwd=root, capture_output=True, text=True, **kwargs)

    provider = root / "provider.cc"
    groups = cases(family)
    if outcomes:
        groups = groups[:2]
    old = groups[0][0]
    argument = {"scalar": "7", "reference": "value"}.get(family, "nullptr")
    preamble = "struct A; struct B;\n" if family in ("member", "method") else ""
    local = "int value=7;" if family == "reference" else ""
    (root / "client.cc").write_text(
        f'#include "api.hpp"\nint (*p)({old})=&probe; '
        f"int main(){{{local}return p({argument})!=7;}}\n"
    )
    header = root / "api.hpp"
    header.write_text(preamble + f"int probe({old});\n")
    definition = (
        '#include "api.hpp"\nusing Expected = int(%s);\n'
        "static_assert(__is_same(decltype(probe), Expected));\n"
        "int probe(%s){return 7;}\n"
    )
    provider.write_text(definition % (old, old))
    build = [*cc, "-shared", "-fPIC", "provider.cc", "-o", "libprobe.so"]
    run(build, check=True)
    run([*cc, "client.cc", "-L.", "-lprobe", "-o", "client"], check=True)
    imports = run(["nm", "-D", "-u", "client"], check=True).stdout.split()
    (imported,) = [symbol for symbol in imports if symbol.startswith("_Z5probe")]
    exported = set()
    for spellings in groups:
        canonical = spellings[0]
        provider.write_text(definition % (canonical, canonical))
        reference = None
        for parameter, flag in itertools.product(spellings, FLAGS):
            header.write_text(preamble + f"int probe({parameter});\n")
            flags = [flag] if flag else []
            run([*build, *flags], check=True)
            binary = (root / "libprobe.so").read_bytes()
            if reference is None:
                reference = binary
                names = run(["nm", "-D", "--defined-only", "libprobe.so"], check=True)
                (symbol,) = [
                    s for s in names.stdout.split() if s.startswith("_Z5probe")
                ]
                if symbol in exported:
                    raise ValueError((canonical, "duplicate linkage name", symbol))
                exported.add(symbol)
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
            if compact or outcomes:
                break


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--family",
        choices=FAMILIES,
        default="scalar",
    )
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument(
        "--outcomes",
        action="store_true",
        help="one passing and one failing fixed-client case per family",
    )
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
        writer.writerows(replay(Path(tmp), args.compact, args.family, args.outcomes))
