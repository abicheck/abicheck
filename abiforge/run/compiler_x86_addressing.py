"""Verify GCC x86 addressing choices from driver settings to ELF and clients."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.descriptions import describe_reloc_type
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection

from abiforge.model.compiler_x86_addressing import (
    ELF_MODES,
    MACHINE_OPTIONS,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_multilib import (
    LIBRARY,
    SYMBOL,
    check_layout,
    execute_client,
    freeze_clients,
    inspect_provider,
    link_diagnostic_lines,
    link_diagnostics,
    prepare_fixture,
    shared_flags,
    tool_args,
)
from abiforge.run.compiler_option_interactions import dynamic_symbols, native_gcc
from abiforge.run.single_factors import run

_PROVIDER = """\
#include "packet.h"
extern const int mode_table[256];
int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide
        + (packet->payload != 0) + mode_table[packet->tag];
}
"""
_TABLE = "const int mode_table[256] = {[2] = 5, [7] = 9};\n"
_EXPORTS = "{ global: mode_score; local: *; };\n"
_TABLE_ASM = re.compile(
    r"^[ \t]*(mov[ql])[ \t]+mode_table@(GOT(?:PCREL)?)\(", re.MULTILINE
)
_OPCODE = re.compile(r"^\s*[0-9a-f]+:\s+((?:[0-9a-f]{2}[ \t]+)+)")
_GOT_FAILURE = re.compile(
    r"/abiforge/x86-addressing/provider\.c:\d+:\(\.text\+0x[0-9a-f]+\): "
    r"undefined reference to `_GLOBAL_OFFSET_TABLE_'"
)


def _compiler_flags(work: Path, cc: str, profile: Profile) -> list[str]:
    return [
        cc,
        *profile.compiler,
        "-x",
        "c",
        "-std=c11",
        "-O2",
        "-fPIC",
        "-gdwarf-5",
        "-gno-record-gcc-switches",
        f"-fdebug-prefix-map={work}=/abiforge/x86-addressing",
    ]


def _link_flags(work: Path, profile: Profile) -> list[str | Path]:
    return [
        *shared_flags((profile.linker,)),
        "-Xlinker",
        "--version-script",
        "-Xlinker",
        work / "exports.map",
    ]


def _observe_driver(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    command = _compiler_flags(work, cc, profile)
    query = run(
        [*command, "-Q", "--help=target", "-c", "-", "-o", "/dev/null"],
        work,
        "",
        check=False,
    )
    active = {profile.machine}
    if profile.machine == "-m16":
        active.add("-m32")
    expected = {
        flag: "[enabled]" if flag in active else "[disabled]"
        for flag in MACHINE_OPTIONS
    }
    expected["-maddress-mode="] = profile.address_mode
    settings = {
        fields[0]: fields[1]
        for line in query.stdout.splitlines()
        if len(fields := line.split()) == 2 and fields[0] in expected
    }
    trace = run([*command, "-###", "-c", "provider.c", "-o", "/dev/null"], work)
    asm = [a for a in tool_args(trace.stderr, "as") if a in {"--32", "--64", "--x32"}]
    link_trace = run(
        [cc, *_link_flags(work, profile), "-###", "provider.o", "-o", "/dev/null"], work
    )
    linker = tool_args(link_trace.stderr, "collect2")
    emulations = [b for a, b in zip(linker, linker[1:]) if a == "-m"]
    expected_asm = "--32" if profile.machine == "-m16" else "--" + profile.machine[2:]
    if (
        settings != expected
        or query.returncode != int(profile.rejection is not None)
        or query.stderr.splitlines()
        != ([profile.rejection] if profile.rejection else [])
        or asm != [expected_asm]
        or emulations != [ELF_MODES[profile.linker].linker_emulation]
    ):
        raise ValueError(f"{profile.name}: unexpected target query or driver trace")
    return {
        "settings": settings,
        "planned_assembler_mode": asm[0],
        "planned_linker_emulation": emulations[0],
    }


def _code_observation(obj: Path, assembly: bytes, profile: Profile) -> dict[str, Any]:
    source = assembly.decode()
    code16 = any(line.strip() == ".code16gcc" for line in source.splitlines())
    loads = _TABLE_ASM.findall(source)
    mnemonic = "movq" if profile.address_mode == "long" else "movl"
    addressing = "GOTPCREL" if profile.machine in {"-mx32", "-m64"} else "GOT"
    if code16 != (profile.machine == "-m16") or loads != [(mnemonic, addressing)]:
        raise ValueError(f"{obj}: unexpected code16 directive or table load {loads}")

    options = ["-mi8086"] if code16 else []
    dumped = run(
        ["objdump", "-dr", "--insn-width=16", *options, f"--disassemble={SYMBOL}", obj],
        obj.parent,
    )
    lines = dumped.stdout.splitlines()
    instructions = [
        match[1].split() for line in lines if (match := _OPCODE.match(line))
    ]
    encoding = [
        match[1].split()
        for previous, current in zip(lines, lines[1:])
        if f"{profile.table_relocation}\tmode_table" in current
        and (match := _OPCODE.match(previous))
    ]
    decoded = run(["readelf", "-Wr", obj], obj.parent)
    relocs = re.findall(r"\b(R_[A-Z0-9_]+)\s+[\da-f]+\s+mode_table\b", decoded.stdout)
    if (
        dumped.stderr
        or decoded.stderr
        or not instructions
        or len(encoding) != 1
        or relocs != [profile.table_relocation]
        or (
            profile.machine in {"-m16", "-m32"}
            and (instructions[0][0] == "66") != code16
        )
    ):
        raise ValueError(
            f"{obj}: unexpected table relocation or machine encoding {relocs}, {encoding}"
        )
    return {
        "assembly_sha256": hashlib.sha256(assembly).hexdigest(),
        "code16gcc": code16,
        "table_load": mnemonic,
        "table_relocation": relocs[0],
        "first_instruction_bytes": instructions[0],
        "table_load_bytes": encoding[0],
    }


def _linked_relocations(library: Path, profile: Profile) -> list[str]:
    with library.open("rb") as stream:
        elf = ELFFile(stream)
        relocations = [
            describe_reloc_type(reloc["r_info_type"], elf)
            for section in elf.iter_sections()
            if isinstance(section, RelocationSection)
            and section.name in {".rel.dyn", ".rela.dyn"}
            for reloc in section.iter_relocations()
        ]
    expected = ["R_386_RELATIVE"] if profile.machine == "-m16" else []
    if relocations != expected:
        raise ValueError(f"{library}: unexpected dynamic relocations {relocations}")
    return relocations


def _matches_link_diagnostics(messages: list[str], profile: Profile) -> bool:
    source, target = ELF_MODES[profile.machine], ELF_MODES[profile.linker]
    expected = link_diagnostics(source, target)
    if source.machine == "EM_386" and target.bits == 64:
        return (
            len(messages) == len(expected) + 2
            and messages[1] == f"provider.o: in function `{SYMBOL}':"
            and bool(_GOT_FAILURE.fullmatch(messages[2]))
            and messages[:1] + messages[3:] == expected
        )
    return messages == expected


def _build(
    work: Path,
    cc: str,
    directory: Path,
    profile: Profile,
    table: Path,
    *,
    swapped: bool,
) -> tuple[Path | None, dict[str, Any]]:
    directory.mkdir(parents=True)
    obj, assembly = directory / "provider.o", directory / "provider.s"
    compile_flags = [
        *_compiler_flags(work, cc, profile),
        *(["-DREORDER_FIELDS"] if swapped else []),
    ]
    result = run([*compile_flags, "-c", "provider.c", "-o", obj], work, check=False)
    diagnostics = result.stderr.splitlines()
    expected = [profile.rejection] if profile.rejection else []
    if (
        result.stdout
        or diagnostics != expected
        or result.returncode != int(bool(expected))
        or obj.exists() == bool(expected)
    ):
        raise ValueError(f"{profile.name}: unexpected compile outcome {result.stderr}")
    compiled = {"exit": result.returncode, "diagnostics": diagnostics}
    if profile.rejection:
        return None, {
            "compile": compiled,
            "object": None,
            "link": None,
            "library": None,
        }

    emitted = run([*compile_flags, "-S", "provider.c", "-o", assembly], work)
    if emitted.stdout or emitted.stderr:
        raise ValueError(
            f"{profile.name}: unexpected assembler source diagnostics {emitted.stderr}"
        )
    mode = ELF_MODES[profile.machine]
    object_observation = {
        **inspect_provider(obj, mode, "ET_REL", language="c", swapped=swapped),
        **_code_observation(obj, assembly.read_bytes(), profile),
    }
    library = directory / LIBRARY
    linked = run(
        [cc, *_link_flags(work, profile), obj.name, table, "-o", library.name],
        directory,
        check=False,
    )
    link_messages = link_diagnostic_lines(linked.stderr)
    if (
        linked.stdout
        or not _matches_link_diagnostics(link_messages, profile)
        or linked.returncode != int(not profile.link_accepted)
        or library.exists() != profile.link_accepted
    ):
        raise ValueError(f"{profile.name}: unexpected link outcome {linked.stderr}")
    link = {"exit": linked.returncode, "diagnostics": link_messages}
    if not profile.link_accepted:
        return None, {
            "compile": compiled,
            "object": object_observation,
            "link": link,
            "library": None,
        }
    if dynamic_symbols(library, "--defined-only").keys() != {SYMBOL}:
        raise ValueError(f"{library}: unexpected dynamic exports")
    return library, {
        "compile": compiled,
        "object": object_observation,
        "link": link,
        "library": {
            **inspect_provider(library, mode, "ET_DYN", language="c", swapped=swapped),
            "dynamic_relocations": _linked_relocations(library, profile),
        },
    }


def _observe_client(
    old: Path,
    new: Path,
    profile: Profile,
    clients: dict[str, Path],
    controls: dict[str, Any],
) -> dict[str, Any]:
    if profile.machine == "-m16":
        return {
            "status": "not-run",
            "reason": "the provider requires a 16-bit code segment",
        }
    client = clients[profile.machine]
    baseline = controls[profile.machine]["baseline"]
    outcomes = {}
    for name, library, value in (("original", old, 29), ("swapped", new, 43)):
        outcomes[name] = execute_client(client, library.parent, value)
        expected = (
            {"status": "executed", "exit": value}
            if baseline["status"] == "executed"
            else baseline
        )
        if outcomes[name] != expected:
            raise ValueError(
                f"{profile.name}: client did not reproduce the runtime control"
            )
    return outcomes


def _observe(
    work: Path,
    cc: str,
    profile: Profile,
    table: Path,
    clients: dict[str, Path],
    controls: dict[str, Any],
) -> dict[str, Any]:
    compiler = _observe_driver(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, before = _build(
        work, cc, directory / "original", profile, table, swapped=False
    )
    new, after = _build(work, cc, directory / "swapped", profile, table, swapped=True)
    artifacts: dict[str, Any] = {
        "original": before,
        "swapped": after,
        "client": None,
        "checker": None,
    }
    if old is not None and new is not None:
        artifacts["client"] = _observe_client(old, new, profile, clients, controls)
        artifacts["checker"] = check_layout(old, new)
    return {
        "flags": profile.flags,
        "stage_flags": {"compile": profile.compiler, "link": (profile.linker,)},
        "observation": {"compiler": compiler, **artifacts},
        "artifact_observation": artifacts,
    }


def _check_cover(rows: dict[str, Any], cover: dict[Profile, Profile], key: str) -> None:
    for profile, representative in cover.items():
        if (
            profile.name in rows
            and rows[profile.name][key] != rows[representative.name][key]
        ):
            raise ValueError(
                f"{profile.name}: observations differ from {representative.name}"
            )
    names = {rep.name for rep in cover.values()}
    if len({json.dumps(rows[name][key], sort_keys=True) for name in names}) != len(
        names
    ):
        raise ValueError("two compact profiles produced identical observations")


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(compiler: tuple[str, ...], linker: str, side: str) -> Path:
        return (
            work / "profiles" / cover[Profile(compiler, linker)].name / side / LIBRARY
        )

    x32_short = ("-mx32", "-maddress-mode=short")
    x32_long = ("-mx32", "-maddress-mode=long")
    return public_controls(
        work,
        (
            (
                "i386_code_width_same_layout",
                library(("-m16",), "-m32", "original"),
                library(("-m32",), "-m32", "original"),
            ),
            (
                "x32_address_width_same_layout",
                library(x32_short, "-mx32", "original"),
                library(x32_long, "-mx32", "original"),
            ),
            (
                "code16_reordered_layout",
                library(("-m16",), "-m32", "original"),
                library(("-m16",), "-m32", "swapped"),
            ),
            (
                "x32_long_reordered_layout",
                library(x32_long, "-mx32", "original"),
                library(x32_long, "-mx32", "swapped"),
            ),
        ),
    )


def _prepare(work: Path, cc: str) -> dict[str, Path]:
    prepare_fixture(work)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "table.c").write_text(_TABLE)
    (work / "exports.map").write_text(_EXPORTS)
    tables = {}
    for flag in MACHINE_OPTIONS[1:]:
        table = work / f"table{flag}.o"
        run(
            [
                cc,
                flag,
                "-x",
                "c",
                "-std=c11",
                "-O2",
                "-fPIC",
                "-c",
                "table.c",
                "-o",
                table,
            ],
            work,
        )
        tables[flag] = table
    # BFD uses the same ELF emulation for both i386 link spellings.
    tables["-m16"] = tables["-m32"]
    return tables


def replay(
    work: Path, cc: str = "g++", *, compact: bool = False, artifacts_only: bool = False
) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    tables = _prepare(work, cc)
    frozen = work / "frozen"
    prepare_fixture(frozen)
    clients, controls = freeze_clients(frozen, cc)
    joint = minimum_cover()
    artifact_cover = minimum_cover(artifacts_only=True)
    cover = artifact_cover if artifacts_only else joint
    profiles = dict.fromkeys(cover.values()) if compact or artifacts_only else cover
    rows = {
        profile.name: _observe(
            work, cc, profile, tables[profile.linker], clients, controls
        )
        for profile in profiles
    }
    if not artifacts_only:
        _check_cover(rows, joint, "observation")
    _check_cover(rows, artifact_cover, "artifact_observation")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "artifacts"
        if artifacts_only
        else "compact"
        if compact
        else "reference",
        "controls": {
            "clients": controls,
            "public_comparisons": _public_checks(work, artifact_cover),
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: r.name for p, r in joint.items()},
            "minimum_replacements": len(set(joint.values())),
            "artifact_profile_to_representative": {
                p.name: r.name for p, r in artifact_cover.items()
            },
            "minimum_artifact_replacements": len(set(artifact_cover.values())),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--compact", action="store_true")
    modes.add_argument("--artifacts", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(
            Path(tmp), args.cc, compact=args.compact, artifacts_only=args.artifacts
        )
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
