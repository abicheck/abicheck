"""Replay per-symbol GCC sections and GNU ld garbage collection."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.elffile import ELFFile
from elftools.elf.sections import SymbolTableSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_sections import (
    DEAD_DATA,
    DEAD_FUNCTION,
    LIVE_DATA,
    LIVE_FUNCTION,
    PROBE,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.compiler_pic_pie import run_exit_client
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "libsections.so"
_OBJECT = "provider.o"
_FIXTURE_SYMBOLS = {DEAD_DATA, DEAD_FUNCTION, LIVE_DATA, LIVE_FUNCTION, PROBE}
_PROVIDER = """\
#define HIDDEN __attribute__((visibility("hidden")))
HIDDEN int live_data = 5;
HIDDEN int dead_data = 29;
HIDDEN int live_fn(void) { return 12; }
HIDDEN int dead_fn(void) { return 37; }
int dep_probe(void) { return live_fn() + live_data; }
"""
_CLIENT = """\
int dep_probe(void);
int main(void) { return dep_probe(); }
"""
_TRACE = re.compile(r"removing unused section '([^']+)' in file '([^']+)'")


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sections(path: Path) -> dict[str, str]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        table = elf.get_section_by_name(".symtab")
        if not isinstance(table, SymbolTableSection):
            raise ValueError(f"{path}: missing ELF symbol table")
        result = {}
        for symbol in table.iter_symbols():
            if symbol.name not in _FIXTURE_SYMBOLS:
                continue
            index = symbol["st_shndx"]
            if not isinstance(index, int) or symbol.name in result:
                raise ValueError(f"{path}: unexpected symbol {symbol.name}")
            result[symbol.name] = elf.get_section(index).name
        return result


def _compile(work: Path, cc: str, profile: Profile) -> tuple[Path, dict[str, Any]]:
    work.mkdir(parents=True)
    obj = work / _OBJECT
    proc = run(
        [cc, "-x", "c", "-O0", "-fPIC", *profile.compile_argv, "-c", "-", "-o", obj],
        work,
        _PROVIDER,
    )
    sections = _sections(obj)
    if sections != profile.object_sections or proc.stderr or proc.stdout:
        raise ValueError(
            f"{profile.name}: unexpected object sections or diagnostics: {sections}, {proc}"
        )
    return obj, {"sha256": _digest(obj), "sections": sections}


def _link(
    directory: Path, cc: str, obj: Path, profile: Profile
) -> tuple[Path, dict[str, Any]]:
    directory.mkdir(parents=True)
    library = directory / _LIBRARY
    proc = run(
        [
            cc,
            "-shared",
            "-Wl,--build-id=none",
            f"-Wl,-soname,{_LIBRARY}",
            "-Wl,--print-gc-sections",
            *profile.link_argv,
            obj,
            "-o",
            library,
        ],
        directory,
    )
    expected_removed = sorted(
        profile.object_sections[name] for name in profile.removed_symbols
    )
    removed = sorted(
        section
        for section, source in _TRACE.findall(proc.stderr)
        if Path(source) == obj
    )
    if proc.stdout or any(not _TRACE.search(line) for line in proc.stderr.splitlines()):
        raise ValueError(f"{profile.name}: unexpected linker diagnostics {proc}")
    if removed != expected_removed:
        raise ValueError(
            f"{profile.name}: expected removal of {expected_removed}, got {removed}"
        )
    linked = {
        name: ".data" if name in {DEAD_DATA, LIVE_DATA} else ".text"
        for name in _FIXTURE_SYMBOLS.difference(profile.removed_symbols)
    }
    sections = _sections(library)
    exports = dynamic_symbols(library, "--defined-only")
    if sections != linked or exports.keys() != {PROBE} or exports[PROBE][0] != "T":
        raise ValueError(
            f"{profile.name}: unexpected link result {sections}, {exports}"
        )
    return library, {
        "sha256": _digest(library),
        "sections": sections,
        "removed_input_sections": removed,
        "exports": sorted(exports),
    }


def _freeze(work: Path, cc: str) -> tuple[Path, AbiSnapshot, int]:
    default = Profile((), (), (), ())
    obj, _ = _compile(work / "baseline-object", cc, default)
    library, _ = _link(work / "baseline", cc, obj, default)
    client = work / "client"
    run([cc, "-x", "c", "-", "-x", "none", library, "-o", client], work, _CLIENT)
    imports = dynamic_symbols(client, "--undefined-only")
    if PROBE not in imports:
        raise ValueError("the frozen client is missing its original import")
    control = run_exit_client(client, library.parent, 17)
    return client, binary_snapshot(library, "old"), control


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    client, previous, control = _freeze(work, cc)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    objects: dict[tuple[str, ...], tuple[Path, dict[str, Any]]] = {}
    rows = {}
    for profile in selected if compact else cover:
        if profile.compile_argv not in objects:
            objects[profile.compile_argv] = _compile(
                work / "objects" / str(len(objects)), cc, profile
            )
        obj, compiled = objects[profile.compile_argv]
        library, linked = _link(work / "links" / profile.name, cc, obj, profile)
        value = run_exit_client(client, library.parent, 17)
        verdict = CHECKER.judge(previous, binary_snapshot(library, "new"))
        if verdict.verdict != "NO_CHANGE" or verdict.findings:
            raise ValueError(f"{profile.name}: unexpected ABI result {verdict}")
        rows[profile.name] = {
            "flags": profile.flags,
            "compile_argv": profile.compile_argv,
            "link_argv": profile.link_argv,
            "observation": {
                "compiled": compiled,
                "linked": linked,
                "client_exit": value,
                "checker_verdict": verdict.verdict,
                "checker_findings": [],
            },
        }
    for profile in selected if compact else cover:
        rep = cover[profile].name
        if rows[profile.name]["observation"] != rows[rep]["observation"]:
            raise ValueError(f"{profile.name}: section observation differs from {rep}")
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError("two section representatives produce identical observations")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "compact" if compact else "reference",
        "control_client_exit": control,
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
