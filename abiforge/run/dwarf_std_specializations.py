"""Generate ELF exports for application-owned and runtime-only std templates."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from abiforge.run.single_factors import run

_SOURCE = """\
#include <functional>
#include <memory>
#include <optional>

namespace library_api {
struct Key {
    int value;
    bool operator<(const Key& other) const { return value < other.value; }
};
}

"""

_SPECIALIZATIONS = {
    "less": (
        "template struct std::less<library_api::Key>;\n"
        "template struct std::less<int>;\n",
        "std::less<{}>::operator()(",
    ),
    "allocator": (
        "template struct std::allocator<library_api::Key>;\n"
        "template struct std::allocator<int>;\n",
        "std::allocator<{}>::allocator()",
    ),
    "rvalue-optional": (
        "template library_api::Key&& std::optional<library_api::Key>::value() &&;\n"
        "template int&& std::optional<int>::value() &&;\n",
        "std::optional<{}>::value() &&",
    ),
}


@dataclass(frozen=True)
class ExportControl:
    elf: Path
    application: str
    runtime: str


def build(work: Path, *, dwarf_version: int, shared: bool, kind: str) -> ExportControl:
    source = work / "keys.cpp"
    specialization, member = _SPECIALIZATIONS[kind]
    source.write_text(_SOURCE + specialization)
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
    names = [
        name
        for name, binding, *_ in map(str.split, symbols.stdout.splitlines())
        if binding in {"T", "W"}
    ]
    # Constructor aliases need not carry a separate debug declaration.
    debug = run(["readelf", "--debug-dump=info", elf], work)
    debug_linkage_names = {
        line.split()[-1]
        for line in debug.stdout.splitlines()
        if "DW_AT_linkage_name" in line
    }
    demangled = run(["c++filt"], work, "\n".join(names)).stdout.splitlines()
    exports = [
        (spelling, name)
        for spelling, name in zip(demangled, names, strict=True)
        if name in debug_linkage_names
    ]
    (application,) = (
        name
        for spelling, name in exports
        if spelling.startswith(member.format("library_api::Key"))
    )
    (runtime,) = (
        name for spelling, name in exports if spelling.startswith(member.format("int"))
    )
    return ExportControl(elf, application, runtime)
