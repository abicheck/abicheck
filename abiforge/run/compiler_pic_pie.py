"""Prove GCC PIC/PIE selection from ELF relocations, link results and clients."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from elftools.elf.descriptions import describe_reloc_type
from elftools.elf.dynamic import DynamicSection
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection
from elftools.elf.sections import SymbolTableSection

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_pic_pie import (
    Codegen,
    PositionFlags,
    Profile,
    codegen,
    minimum_cover,
    name,
)
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.single_factors import run

if TYPE_CHECKING:
    from abiforge.checkers.abicheck import AbiSnapshot

_LIBRARY = "provider.so"
_DATA = "external"
_SOURCE = 'extern "C" { int external = VALUE; int dep_probe() { return external; } }\n'
_MAIN = """extern "C" int dep_probe();
__attribute__((visibility("hidden"))) int main() { return dep_probe(); }
"""
_OVERRIDE = 'extern "C" { int external = 79; }\n'
_DF_1_PIE = 0x08000000
_R_X86_64_GOTPCRELX = 41


def symbol_relocations(elf: ELFFile, symbol: str) -> list[str]:
    """Read relocation names whose symbol table entries match the fixture symbol."""
    references = []
    for section in elf.iter_sections():
        if not isinstance(section, RelocationSection):
            continue
        table = elf.get_section(section["sh_link"])
        if not isinstance(table, SymbolTableSection):
            raise ValueError(f"{section.name}: relocation section lacks a symbol table")
        for reloc in section.iter_relocations():
            if table.get_symbol(reloc["r_info_sym"]).name == symbol:
                rtype = reloc["r_info_type"]
                # pyelftools releases that recognize the REX form can still
                # lack the plain GOTPCRELX entry.
                if elf.get_machine_arch() == "x64" and rtype == _R_X86_64_GOTPCRELX:
                    references.append("R_X86_64_GOTPCRELX")
                else:
                    references.append(describe_reloc_type(rtype, elf))
    return references


def _macros(work: Path, cc: str, flags: PositionFlags) -> dict[str, int]:
    proc = run([cc, *flags, "-x", "c++", "-E", "-dM", "-"], work, "")
    state = codegen(flags)
    observed = {
        macro: int(values[0])
        for _, macro, *values in map(str.split, proc.stdout.splitlines())
        if macro in ("__PIC__", "__PIE__")
    }
    expected = {
        macro: value
        for macro, value in (("__PIC__", state.pic), ("__PIE__", state.pie))
        if value
    }
    if proc.stderr or observed != expected:
        raise ValueError(
            f"{name(flags)}: expected macro state {expected}, got {observed}"
        )
    return observed


def _object(
    directory: Path, cc: str, flags: PositionFlags, value: int
) -> tuple[Path, list[str]]:
    directory.mkdir(parents=True, exist_ok=True)
    obj = directory / "provider.o"
    run(
        [cc, "-std=c++17", "-O0", *flags, "-x", "c++", "-c", "-", "-o", obj],
        directory,
        _SOURCE.replace("VALUE", str(value)),
    )
    with obj.open("rb") as stream:
        elf = ELFFile(stream)
        if elf["e_type"] != "ET_REL":
            raise ValueError(f"{obj}: expected a relocatable ELF")
        references = symbol_relocations(elf, _DATA)
    expected = [
        "R_X86_64_REX_GOTPCRELX" if codegen(flags).uses_got else "R_X86_64_PC32"
    ]
    if references != expected:
        raise ValueError(
            f"{obj}: expected data relocation {expected}, got {references}"
        )
    return obj, references


def run_exit_client(
    client: Path,
    directory: Path,
    value: int,
    *,
    dependency_directories: tuple[Path, ...] = (),
) -> int:
    """Verify the exit-value fixture with a clean loader environment."""
    proc = subprocess.run(
        [client],
        cwd=directory,
        env={
            "LC_ALL": "C",
            "LD_LIBRARY_PATH": ":".join(map(str, (directory, *dependency_directories))),
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != value or proc.stderr or proc.stdout:
        raise ValueError(
            f"{client} against {directory}: expected exit {value}, got {proc}"
        )
    return proc.returncode


def _frozen_clients(
    work: Path, cc: str, main: Path
) -> tuple[Path, Path, AbiSnapshot, dict[str, int]]:
    baseline = work / "baseline"
    obj, _ = _object(baseline, cc, ("-fPIC",), 17)
    library = baseline / _LIBRARY
    run([cc, "-shared", "-Wl,--build-id=none", obj, main, "-o", library], baseline)
    plain, override = baseline / "client", baseline / "client-override"
    for client, definition in ((plain, ""), (override, _OVERRIDE)):
        run(
            [
                cc,
                "-Wl,--export-dynamic",
                "-x",
                "c++",
                "-",
                "-x",
                "none",
                "-L.",
                "-l:provider.so",
                "-o",
                client,
            ],
            baseline,
            _MAIN + definition,
        )
        if "dep_probe" not in dynamic_symbols(client, "--undefined-only"):
            raise ValueError(f"{client}: expected the original provider import")
    controls = {
        "plain": run_exit_client(plain, baseline, 17),
        "override": run_exit_client(override, baseline, 79),
    }
    return plain, override, binary_snapshot(library, "old"), controls


def _elf(path: Path, mode: str) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        kind = elf["e_type"]
        interp = any(
            segment["p_type"] == "PT_INTERP" for segment in elf.iter_segments()
        )
        dynamic = elf.get_section_by_name(".dynamic")
        if not isinstance(dynamic, DynamicSection):
            raise ValueError(f"{path}: expected ELF dynamic tags")
        flags = [tag["d_val"] for tag in dynamic.iter_tags("DT_FLAGS_1")]
        pie_flag = any(flag & _DF_1_PIE for flag in flags)
        relocations = symbol_relocations(elf, _DATA)
    expected = (
        "ET_EXEC" if mode == "-no-pie" else "ET_DYN",
        mode != "-shared",
        mode == "-pie",
        ["R_X86_64_GLOB_DAT"] if mode == "-shared" else [],
    )
    if (kind, interp, pie_flag, relocations) != expected:
        raise ValueError(
            f"{path}: unexpected output ELF metadata {(kind, interp, pie_flag, relocations)}"
        )
    return {
        "elf_type": kind,
        "interpreter": interp,
        "pie_flag": pie_flag,
        "data_relocations": relocations,
    }


def _link(
    directory: Path,
    cc: str,
    profile: Profile,
    obj: Path,
    main: Path,
    plain: Path,
    override: Path,
    before: AbiSnapshot,
) -> dict[str, Any]:
    directory.mkdir(parents=True)
    output = directory / _LIBRARY
    proc = run(
        [cc, *profile.link_flags, "-Wl,--build-id=none", "-s", obj, main, "-o", output],
        directory,
        check=False,
    )
    rejected = profile.mode == "-shared" and not codegen(profile.compile_flags).uses_got
    if proc.returncode != int(rejected) or proc.stdout or output.is_file() == rejected:
        raise ValueError(f"{profile.name}: unexpected link result: {proc}")
    if rejected:
        if (
            "relocation R_X86_64_PC32 against symbol" not in proc.stderr
            or "can not be used when making a shared object" not in proc.stderr
        ):
            raise ValueError(
                f"{profile.name}: unexpected linker rejection: {proc.stderr}"
            )
        return {
            "exit": proc.returncode,
            "diagnostic": "non-PIC data relocation in shared link",
        }
    if proc.stderr:
        raise ValueError(
            f"{profile.name}: unexpected linker diagnostics: {proc.stderr}"
        )
    observed = {
        "exit": proc.returncode,
        **_elf(output, profile.mode),
        "sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
    }
    if profile.mode == "-shared":
        if dynamic_symbols(output, "--defined-only").keys() != {"dep_probe", _DATA}:
            raise ValueError(f"{output}: unexpected exported surface")
        verdict = CHECKER.judge(before, binary_snapshot(output, "new"))
        if verdict.verdict != "NO_CHANGE" or verdict.findings:
            raise ValueError(
                f"{profile.name}: unexpected shared ABI verdict: {verdict}"
            )
        observed.update(
            exports=["dep_probe", _DATA],
            plain_client=run_exit_client(plain, directory, 43),
            override_client=run_exit_client(override, directory, 79),
            checker_verdict=verdict.verdict,
        )
    else:
        observed["executable_exit"] = run_exit_client(output, directory, 43)
    return observed


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    main = work / "main.o"
    run([cc, "-fPIE", "-x", "c++", "-c", "-", "-o", main], work, _MAIN)
    plain, override, before, controls = _frozen_clients(work, cc, main)
    cover = minimum_cover()
    selected = tuple(dict.fromkeys(cover.values()))
    inputs: dict[PositionFlags, tuple[Path, dict[str, Any]]] = {}
    object_bytes: dict[Codegen, bytes] = {}
    rows: dict[str, Any] = {}
    for profile in selected if compact else cover:
        flags = profile.compile_flags
        if flags not in inputs:
            obj, relocs = _object(work / "objects" / name(flags), cc, flags, 43)
            image = obj.read_bytes()
            if object_bytes.setdefault(codegen(flags), image) != image:
                raise ValueError(
                    f"{profile.name}: object bytes changed within one compiler state"
                )
            inputs[flags] = (
                obj,
                {
                    "macros": _macros(work, cc, flags),
                    "data_relocations": relocs,
                    "object_sha256": hashlib.sha256(image).hexdigest(),
                },
            )
        obj, compiled = inputs[flags]
        linked = _link(
            work / profile.name, cc, profile, obj, main, plain, override, before
        )
        rows[profile.name] = {
            "flags": profile.flags,
            "compile_flags": flags,
            "link_flags": profile.link_flags,
            "observation": {"compiled": compiled, "linked": linked},
        }

    for profile in selected if compact else cover:
        rep = cover[profile].name
        if rows[profile.name]["observation"] != rows[rep]["observation"]:
            raise ValueError(
                f"{profile.name}: object or link observation differs from {rep}"
            )
    if len(
        {json.dumps(rows[p.name]["observation"], sort_keys=True) for p in selected}
    ) != len(selected):
        raise ValueError("two PIC/PIE representatives produce identical observations")
    return {
        "compiler": compiler,
        "target": target,
        "language": "c++17",
        "mode": "compact" if compact else "reference",
        "controls": controls,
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
