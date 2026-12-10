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

_VARIANT_SOURCE = """\
#include <string>
#include <variant>

namespace library_api {
struct Key { std::string value; };
}

template class std::variant<int, std::string>;
template class std::variant<library_api::Key, std::string>;
"""


@dataclass(frozen=True)
class ExportControl:
    elf: Path
    application: str
    runtime: str


def _compile(work: Path, text: str, dwarf_version: int, shared: bool) -> Path:
    source = work / "keys.cpp"
    source.write_text(text)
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
    return elf


def _exports(elf: Path, *, shared: bool) -> list[tuple[str, str]]:
    symbols = run(
        ["nm", *(["-D"] if shared else []), "--defined-only", "--format=posix", elf],
        elf.parent,
    )
    names = [
        name
        for name, binding, *_ in map(str.split, symbols.stdout.splitlines())
        if binding in {"T", "W"}
    ]
    demangled = run(["c++filt"], elf.parent, "\n".join(names)).stdout.splitlines()
    return list(zip(demangled, names, strict=True))


def build(work: Path, *, dwarf_version: int, shared: bool, kind: str) -> ExportControl:
    specialization, member = _SPECIALIZATIONS[kind]
    elf = _compile(work, _SOURCE + specialization, dwarf_version, shared)
    # Constructor aliases need not carry a separate debug declaration.
    debug = run(["readelf", "--debug-dump=info", elf], work)
    debug_linkage_names = {
        line.split()[-1]
        for line in debug.stdout.splitlines()
        if "DW_AT_linkage_name" in line
    }
    exports = [
        (spelling, name)
        for spelling, name in _exports(elf, shared=shared)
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


def build_variant_lambdas(work: Path) -> tuple[Path, dict[str, bool]]:
    elf = _compile(work, _VARIANT_SOURCE, 5, True)
    labels = {
        name: "library_api::Key" in spelling
        for spelling, name in _exports(elf, shared=True)
        if name.startswith("_ZZNSt")
        and "}::operator()<" in spelling
        and "__variant::_Variant_storage" in spelling
    }
    return elf, labels
