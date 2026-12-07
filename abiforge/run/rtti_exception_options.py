"""Measure the RTTI/exception interaction with ELF and a frozen C++ client."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.rtti_exception_options import (
    BASELINE,
    RuntimeProfile,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.single_factors import run

_ABI_SYMBOLS = frozenset({"_ZTI4Item", "_ZTS4Item"})
_STABLE_EXPORTS = frozenset(
    {
        "_ZN4ItemC1Ev",
        "_ZN4ItemC2Ev",
        "_ZN4ItemD0Ev",
        "_ZN4ItemD1Ev",
        "_ZN4ItemD2Ev",
        "_ZTV4Item",
        "signal_item",
        "release_id",
    }
)
_LIBRARY = "libitem.so"
_API = """
struct __attribute__((visibility("default"))) Item { Item(); virtual ~Item(); };
extern "C" __attribute__((visibility("default"))) void signal_item();
extern "C" __attribute__((visibility("default"))) int release_id();
"""
_PROVIDER = (
    _API
    + """
Item::Item() {}
Item::~Item() {}
void signal_item() {
#ifdef __EXCEPTIONS
    throw Item{};
#endif
}
int release_id() { return RELEASE_ID; }
"""
)
_TYPEINFO_CLIENT = (
    _API
    + """
#include <typeinfo>
extern "C" const char* probe_typeinfo() { return typeid(Item).name(); }
extern "C" int probe_exception() {
    try {
        signal_item();
        return 0;
    } catch (const Item&) {
        return 1;
    } catch (...) {
        return 2;
    }
}
"""
)
_FROZEN_HOST = (
    _API
    + """
#include <cstdio>
#include <dlfcn.h>

int main(int, char** argv) {
    std::printf("release=%d\\n", release_id());
    void* plugin = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!plugin) {
        try { signal_item(); } catch (...) { return 4; }
        std::puts("returned");
        std::puts(dlerror());
        return 2;
    }
    auto probe = reinterpret_cast<const char* (*)()>(dlsym(plugin, "probe_typeinfo"));
    auto catching = reinterpret_cast<int (*)()>(dlsym(plugin, "probe_exception"));
    if (!probe || !catching) return 3;
    int caught = catching();
    if (caught == 2) return 4;
    std::puts(caught ? "caught" : "returned");
    std::puts(probe());
    return 0;
}
"""
)


def _build(directory: Path, cc: str, profile: RuntimeProfile, release_id: int) -> Path:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    run(
        [
            cc,
            "-std=c++17",
            *profile.flags(),
            f"-DRELEASE_ID={release_id}",
            "-shared",
            "-fPIC",
            "-s",
            f"-Wl,-soname,{_LIBRARY}",
            "-x",
            "c++",
            "-",
            "-o",
            library,
        ],
        directory,
        _PROVIDER,
    )
    return library


def _freeze_clients(cc: str, baseline: Path) -> tuple[Path, Path]:
    host, plugin = (baseline.with_name(name) for name in ("client", "client.so"))
    common = [cc, "-std=c++17", "-O0", "-frtti", "-fexceptions"]
    source_and_baseline: list[str | Path] = ["-x", "c++", "-", "-x", "none", baseline]
    run(
        [*common, *source_and_baseline, "-ldl", "-o", host],
        baseline.parent,
        _FROZEN_HOST,
    )
    run(
        [
            *common,
            "-fPIC",
            "-shared",
            "-Wl,-z,defs",
            *source_and_baseline,
            "-o",
            plugin,
        ],
        baseline.parent,
        _TYPEINFO_CLIENT,
    )
    if "_ZTI4Item" not in dynamic_symbols(plugin, "--undefined-only"):
        raise ValueError("the frozen plugin did not import Item's typeinfo")
    return host, plugin


def _elf_observation(library: Path) -> tuple[tuple[str, ...], str | None]:
    exports = tuple(sorted(dynamic_symbols(library, "--defined-only")))
    with library.open("rb") as stream:
        elf = ELFFile(stream)
        dynsym = elf.get_section_by_name(".dynsym")
        if not isinstance(dynsym, SymbolTableSection):
            raise ValueError(f"{library.parent.name}: expected a dynamic symbol table")
        dynsym_index = elf.get_section_index(".dynsym")
        tables = dynsym.get_symbol_by_name("_ZTV4Item")
        if not tables or len(tables) != 1:
            raise ValueError(f"{library.parent.name}: expected one Item vtable")
        (vtable,) = tables
        # The primary Itanium vtable begins with offset-to-top, then RTTI.
        # Check the linked pointer's relocation rather than the vtable name.
        slot = vtable["st_value"] + 8
        targets = [
            (
                dynsym.get_symbol(rel["r_info_sym"]).name,
                rel["r_info_type"],
                rel["r_addend"] if rel.is_RELA() else None,
            )
            for section in elf.iter_sections()
            if isinstance(section, RelocationSection)
            and section["sh_link"] == dynsym_index
            for rel in section.iter_relocations()
            if rel["r_offset"] == slot
        ]
        # R_X86_64_64 points directly at the start of the dynamic symbol.
        if targets == [("_ZTI4Item", 1, 0)]:
            return exports, "_ZTI4Item"
        own_section = elf.get_section(vtable["st_shndx"])
        offset = slot - own_section["sh_addr"]
        if targets or own_section.data()[offset : offset + 8] != bytes(8):
            raise ValueError(
                f"{library.parent.name}: unexpected vtable RTTI slot {targets}"
            )
    return exports, None


def _exercise(
    library: Path, clients: tuple[Path, Path], profile: RuntimeProfile, release_id: int
) -> dict[str, Any]:
    exports_typeinfo, rtti_slot, throws = profile.abi()
    expected_exports = _STABLE_EXPORTS | (
        _ABI_SYMBOLS if exports_typeinfo else frozenset()
    )
    exports, slot = _elf_observation(library)
    if set(exports) != expected_exports or slot != ("_ZTI4Item" if rtti_slot else None):
        raise ValueError(
            f"{profile.name}: unexpected dynamic exports or vtable RTTI slot: {exports}, {slot}"
        )
    result = run(
        ["env", "-i", "LC_ALL=C", f"LD_LIBRARY_PATH={library.parent}", *clients],
        library.parent,
        check=False,
    )
    lines = result.stdout.splitlines()
    expected = [f"release={release_id}", "caught" if throws else "returned"]
    if (
        len(lines) != 3
        or lines[:2] != expected
        or result.stderr
        or (exports_typeinfo and (result.returncode != 0 or lines[2] != "4Item"))
        or (
            not exports_typeinfo
            and (
                result.returncode != 2
                or not lines[2].endswith(": undefined symbol: _ZTI4Item")
            )
        )
    ):
        raise ValueError(
            f"{profile.name}: frozen client returned {result.returncode}: {lines!r} {result.stderr!r}"
        )
    return {
        "exports": exports,
        "typeinfo_slot": slot,
        "exception": lines[1],
        "client_exit": result.returncode,
        "client_typeinfo": "_ZTI4Item" if result.returncode == 2 else lines[2],
    }


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    old = _build(work / "baseline", cc, BASELINE, 17)
    clients = _freeze_clients(cc, old)
    control = _exercise(old, clients, BASELINE, 17)
    before = binary_snapshot(old, "old")
    rows = {}
    for profile in selected if compact else cover:
        library = _build(work / profile.name, cc, profile, 73)
        observation = _exercise(library, clients, profile, 73)
        judgement = CHECKER.judge(before, binary_snapshot(library, "new"))
        removed = {
            f.symbol
            for f in judgement.findings
            if f.symbol in _ABI_SYMBOLS and f.impact == "BREAKING"
        }
        expected = frozenset() if profile.abi()[0] else _ABI_SYMBOLS
        if (
            removed != expected
            or (judgement.verdict == "BREAKING") != bool(expected)
            or judgement.verdict == "REFUSED"
        ):
            raise ValueError(
                f"{profile.name}: checker verdict {judgement.verdict} attributed typeinfo loss to {removed}"
            )
        observation["checker"] = {
            "verdict": judgement.verdict,
            "findings": sorted(
                (f.kind, f.symbol, f.impact, tuple(sorted(f.affected_symbols)))
                for f in judgement.findings
            ),
        }
        rows[profile.name] = {"flags": profile.flags(), "observation": observation}
    for profile in selected if compact else cover:
        representative = cover[profile]
        if (
            rows[profile.name]["observation"]
            != rows[representative.name]["observation"]
        ):
            raise ValueError(
                f"{profile.name}: observation differs from representative {representative.name}"
            )
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "control": control,
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: rep.name for p, rep in cover.items()},
            "minimum_replacements": len(selected),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        receipt = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    main()
