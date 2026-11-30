"""Replay the fixed-int template-argument reduction on Linux ELF/Itanium."""

import argparse
import subprocess
import tempfile
from pathlib import Path


def check(driver: str) -> None:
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
        client = common + "".join(f"void f(Tag<{n}>);\n" for n in range(256))
        calls = "int main(){" + "".join(f"f(Tag<{n}>{{}});" for n in range(256)) + "}"
        build("-c", "-o", "client.o", source=client + calls)
        for spelling in (str, lambda n: f"0{n:o}", hex, bin):
            provider = common + "".join(
                f"void f(Tag<{spelling(n)}>) {{}}\n" for n in range(256)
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("driver")
    check(parser.parse_args().driver)
