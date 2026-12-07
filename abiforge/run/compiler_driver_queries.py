"""Test direct GCC driver query modes for absence of a replacement artifact."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import TypedDict

from abiforge.run.single_factors import run

_QUERIES = {
    "-###": "-###",
    "--help": "--help",
    "--help={common|optimizers|params|target|warnings|[^]{joined|separate|undocumented}}[,...].": "--help=target",
    "--target-help": "--target-help",
    "--version": "--version",
    "-dumpmachine": "-dumpmachine",
    "-dumpspecs": "-dumpspecs",
    "-dumpversion": "-dumpversion",
    "-print-file-name=<lib>": "-print-file-name=libstdc++.so",
    "-print-libgcc-file-name": "-print-libgcc-file-name",
    "-print-multi-directory": "-print-multi-directory",
    "-print-multi-lib": "-print-multi-lib",
    "-print-multi-os-directory": "-print-multi-os-directory",
    "-print-multiarch": "-print-multiarch",
    "-print-prog-name=<prog>": "-print-prog-name=as",
    "-print-search-dirs": "-print-search-dirs",
    "-print-sysroot": "-print-sysroot",
    "-print-sysroot-headers-suffix": "-print-sysroot-headers-suffix",
}
_VALID = 'extern "C" int provider() { return 19; }\n'
_MARKER = "AbiForge compilation reached the probe"
_POISON = f"#error {_MARKER}\n" + _VALID


class DriverQuery(TypedDict):
    argument: str
    valid_input_exit: int
    rejected_source_input_exit: int


def measure_driver_queries(
    work: Path, cc: str, options: Mapping[str, list[str]]
) -> dict[str, DriverQuery]:
    """Check both compilable input and a source that fails if compiled."""
    work.mkdir(parents=True)
    product = work / "libprobe.so"
    compile_flags: list[str | Path] = [
        "-x",
        "c++",
        "-",
        "-shared",
        "-fPIC",
        "-o",
        product,
    ]

    run([cc, *compile_flags], work, _VALID)
    if not product.read_bytes().startswith(b"\x7fELF"):
        raise ValueError("the valid driver control did not emit a shared ELF")
    product.unlink()
    control = run([cc, *compile_flags], work, _POISON, check=False)
    if not control.returncode or _MARKER not in control.stderr or product.exists():
        raise ValueError(
            "the deliberately rejected source did not reach normal compilation"
        )

    observations: dict[str, DriverQuery] = {}
    for spelling, argument in _QUERIES.items():
        if spelling not in options:
            continue
        exits = []
        for source in (_VALID, _POISON):
            result = run([cc, argument, *compile_flags], work, source, check=False)
            unavailable = (
                argument == "-print-sysroot-headers-suffix"
                and result.returncode == 1
                and "not configured with sysroot headers suffix" in result.stderr
            )
            if (
                (result.returncode != 0 and not unavailable)
                or _MARKER in result.stderr
                or product.exists()
            ):
                raise ValueError(
                    f"{argument}: unexpected compilation or result {result.returncode}: {result.stderr}"
                )
            exits.append(result.returncode)
        observations[spelling] = {
            "argument": argument,
            "valid_input_exit": exits[0],
            "rejected_source_input_exit": exits[1],
        }
    return observations
