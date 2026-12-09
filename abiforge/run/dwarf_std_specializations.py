"""Generate ELF exports for application-owned and runtime-only std templates."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from abiforge.run.single_factors import run

_SOURCE = """\
#include <functional>

namespace library_api {
struct Key {
    int value;
    bool operator<(const Key& other) const { return value < other.value; }
};
}

template struct std::less<library_api::Key>;
template struct std::less<int>;
"""


@dataclass(frozen=True)
class ExportControl:
    elf: Path
    application: str
    runtime: str


def build(work: Path, *, dwarf_version: int, shared: bool) -> ExportControl:
    source = work / "keys.cpp"
    source.write_text(_SOURCE)
    elf = work / ("libkeys.so" if shared else "keys.o")
    run(
        [
            "g++",
            "-std=c++17",
            f"-gdwarf-{dwarf_version}",
            "-O0",
            "-fPIC",
            "-shared" if shared else "-c",
            source,
            "-o",
            elf,
        ],
        work,
    )
    symbols = run(
        ["nm", *(["-D"] if shared else []), "--defined-only", "--format=posix", elf],
        work,
    )
    names = [line.split()[0] for line in symbols.stdout.splitlines()]
    demangled = run(["c++filt"], work, "\n".join(names)).stdout.splitlines()
    exports = dict(zip(demangled, names, strict=True))
    (application,) = (
        name
        for spelling, name in exports.items()
        if spelling.startswith("std::less<library_api::Key>::operator()(")
    )
    (runtime,) = (
        name
        for spelling, name in exports.items()
        if spelling.startswith("std::less<int>::operator()(")
    )
    return ExportControl(elf, application, runtime)
