"""Replay the fixed-int template-argument reduction on Linux ELF/Itanium."""

import argparse
import csv
import subprocess
import tempfile
from pathlib import Path

DRAFT = "n4950"
RULE = "fixed-int-template-argument"
VALUES = range(256)
SPELLINGS = {
    "decimal-literal": str,
    "octal-literal": lambda n: f"0{n:o}",
    "hexadecimal-literal": hex,
    "binary-literal": bin,
}


def check(driver: str) -> dict:
    def build(*args: str, source: str) -> None:
        subprocess.run(
            [driver, "-std=c++23", "-pedantic-errors", "-x", "c++", "-", *args],
            input=source,
            text=True,
            check=True,
            cwd=root,
        )

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        # Each overload has a different argument value. Link the frozen decimal
        # client separately against each alternative spelling of all 256 values.
        common = "template<int I> struct Tag {};\n"
        client = common + "".join(f"void f(Tag<{n}>);\n" for n in VALUES)
        calls = "int main(){" + "".join(f"f(Tag<{n}>{{}});" for n in VALUES) + "}"
        build("-c", "-o", "client.o", source=client + calls)
        verified_cells = 0
        for spelling in SPELLINGS.values():
            provider = common + "".join(
                f"void f(Tag<{spelling(n)}>) {{}}\n" for n in VALUES
            )
            build("-fsyntax-only", source=provider + calls)
            build("-shared", "-fPIC", "-o", "libprobe.so", source=provider)
            subprocess.run(
                [
                    driver,
                    "client.o",
                    "-L.",
                    "-lprobe",
                    "-Wl,-rpath,$ORIGIN",
                    "-o",
                    "client",
                ],
                cwd=root,
                check=True,
            )
            subprocess.run([root / "client"], cwd=root, check=True)
            verified_cells += len(VALUES)
        # Scope counterexamples: deduction observes signedness, preprocessing
        # can observe digits before the integer-literal rule applies.
        build(
            "-fsyntax-only",
            source="""
            #include <type_traits>
            #define STR(x) #x
            template<auto> struct D {};
            static_assert(!std::is_same_v<D<42>, D<42u>>);
            static_assert(sizeof(STR(42)) != sizeof(STR(0x2a)));
        """,
        )

    return {
        "draft": DRAFT,
        "rule": RULE,
        "compiler": subprocess.check_output(
            [driver, "--version"], text=True
        ).splitlines()[0],
        "target": subprocess.check_output([driver, "-dumpmachine"], text=True).strip(),
        "observation": "source call and frozen import",
        "reference_cells_verified": verified_cells,
        "representative_cells_required": len(VALUES),
        "cells_saved": verified_cells - len(VALUES),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("drivers", nargs="+")
    parser.add_argument(
        "--out", type=Path, help="Write per-profile metrics after successful replays"
    )
    args = parser.parse_args()
    rows = [check(driver) for driver in args.drivers]
    if args.out:
        with args.out.open("w", newline="") as output:
            writer = csv.DictWriter(
                output, fieldnames=list(rows[0]), lineterminator="\n"
            )
            writer.writeheader()
            writer.writerows(rows)
