"""Verify ordered x86 multilib selections through GCC, ELF and frozen consumers."""

from __future__ import annotations

import argparse
import errno
import hashlib
import json
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from elftools.elf.dynamic import DynamicSection
from elftools.elf.elffile import ELFFile
from elftools.elf.segments import InterpSegment

from abiforge.checkers.abicheck import CHECKER
from abiforge.model.compiler_multilib import MODES, Mode, Profile, minimum_cover
from abiforge.run.compiler_location_fixture import public_controls
from abiforge.run.compiler_option_interactions import (
    binary_snapshot,
    dynamic_symbols,
    native_gcc,
)
from abiforge.run.single_factors import run

LIBRARY = "libmultilib_fixture.so"
_RECORD = "ModePacket"
SYMBOL = "mode_score"
_HEADER = """\
struct ModePacket {
#ifdef REORDER_FIELDS
    long extent;
    unsigned char tag;
#else
    unsigned char tag;
    long extent;
#endif
    long long wide;
    void *payload;
};
#ifdef __cplusplus
extern "C"
#endif
int mode_score(const struct ModePacket *);
"""
_PROVIDER = """\
#include "packet.h"
int mode_score(const struct ModePacket *packet) {
    return 3 * packet->tag + (int)packet->extent + (int)packet->wide + (packet->payload != 0);
}
"""
_CLIENT = """\
#include "packet.h"
#ifndef MULTILIB_PROBE
static const struct ModePacket packet = {2, 7, 11, 0};
#endif
__attribute__((force_align_arg_pointer, noreturn))
void _start(void) {
#ifdef MULTILIB_PROBE
    const int value = 19;
#else
    const int value = mode_score(&packet);
#endif
#ifdef __i386__
    __asm__ volatile("int $0x80" : : "a"(1), "b"(value));
#else
# ifdef __ILP32__
    const unsigned int exit_call = 0x4000003c;
# else
    const unsigned int exit_call = 60;
# endif
    __asm__ volatile("syscall" : : "a"(exit_call), "D"(value) : "rcx", "r11", "memory");
#endif
    __builtin_unreachable();
}
"""
_BFD_PREFIX = re.compile(r"^[^\n]*[/ ]?ld(?:\.bfd)?: ", re.MULTILINE)


def _source_flags(language: str) -> tuple[str, str, str]:
    return "-x", language, "-std=c11" if language == "c" else "-std=c++17"


def tool_args(trace: str, program: str) -> list[str]:
    invocations = []
    for line in trace.splitlines():
        if line.startswith((" ", "\t")) and (words := shlex.split(line)):
            if Path(words[0]).name == program:
                invocations.append(words[1:])
    if len(invocations) != 1:
        raise ValueError(f"expected one {program} command in GCC trace: {trace}")
    return invocations[0]


def shared_flags(flags: tuple[str, ...]) -> tuple[str, ...]:
    return (
        *flags,
        "-fuse-ld=bfd",
        "-nostdlib",
        "-shared",
        "-Wl,--build-id=none",
        f"-Wl,-soname,{LIBRARY}",
    )


def _observe_compiler(work: Path, cc: str, profile: Profile) -> dict[str, Any]:
    mode = MODES[profile.compile_mode]
    command = [cc, *profile.compile_flags, *_source_flags(profile.language)]
    macro_query = run([*command, "-dM", "-E", "-"], work, "")
    expected = {
        "__SIZEOF_INT__": "4",
        "__SIZEOF_LONG__": str(mode.word_bytes),
        "__SIZEOF_POINTER__": str(mode.word_bytes),
        "__i386__": "1" if mode.machine == "EM_386" else None,
        "__x86_64__": "1" if mode.machine == "EM_X86_64" else None,
        "__ILP32__": "1" if mode.bits == 32 else None,
        "__LP64__": "1" if mode.bits == 64 else None,
        "__cplusplus": "201703L" if profile.language == "c++" else None,
    }
    macros = dict(
        re.findall(
            r"^#define ([A-Za-z0-9_]+) ([^\n]+)$", macro_query.stdout, re.MULTILINE
        )
    )
    actual = {name: macros.get(name) for name in expected}
    source_trace = run([*command, "-###", "-c", "provider.c", "-o", "/dev/null"], work)
    assembler_argv = tool_args(source_trace.stderr, "as")
    assembler_modes = [
        flag for flag in assembler_argv if flag in {"--32", "--64", "--x32"}
    ]
    link_trace = run(
        [
            cc,
            *shared_flags(profile.link_flags),
            "-###",
            "provider.o",
            "-o",
            "/dev/null",
        ],
        work,
    )
    linker_argv = tool_args(link_trace.stderr, "collect2")
    emulations = [
        following
        for option, following in zip(linker_argv, linker_argv[1:])
        if option == "-m"
    ]
    if (
        macro_query.stderr
        or actual != expected
        or assembler_modes != ["--" + profile.compile_mode[2:]]
        or emulations != [MODES[profile.link_mode].linker_emulation]
    ):
        raise ValueError(
            f"{profile.name}: unexpected macros, assembler mode or linker emulation "
            f"{actual}, {assembler_modes}, {emulations}"
        )
    return {
        "macros": actual,
        "assembler": assembler_modes[0],
        "linker_emulation": emulations[0],
    }


def _require_elf(path: Path, elf: ELFFile, mode: Mode, kind: str) -> None:
    observed = (elf.elfclass, elf["e_machine"], elf["e_type"], elf.little_endian)
    if observed != (mode.bits, mode.machine, kind, True):
        raise ValueError(f"{path}: unexpected ELF identity {observed}")


def inspect_provider(
    path: Path,
    mode: Mode,
    kind: str,
    *,
    language: str,
    swapped: bool,
    source_name: str | None = None,
) -> dict[str, Any]:
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        _require_elf(path, elf, mode, kind)
        units = list(elf.get_dwarf_info().iter_CUs())
        if source_name is not None:
            units = [
                unit
                for unit in units
                if (name := unit.get_top_DIE().attributes.get("DW_AT_name"))
                and name.value == source_name.encode()
            ]
        if len(units) != 1 or units[0]["address_size"] != mode.word_bytes:
            raise ValueError(f"{path}: unexpected DWARF address size")
        unit = units[0]
        producer = unit.get_top_DIE().attributes["DW_AT_producer"].value.decode()
        dialect = "GNU C11 " if language == "c" else "GNU C++17 "
        records = [
            die
            for die in unit.iter_DIEs()
            if die.tag == "DW_TAG_structure_type"
            and (name := die.attributes.get("DW_AT_name"))
            and name.value == _RECORD.encode()
        ]
        if not producer.startswith(dialect) or len(records) != 1:
            raise ValueError(
                f"{path}: expected {dialect.strip()} and one fixture record"
            )
        record = records[0]
        size = record.attributes["DW_AT_byte_size"].value
        offsets = {
            member.attributes["DW_AT_name"].value.decode(): member.attributes[
                "DW_AT_data_member_location"
            ].value
            for member in record.iter_children()
        }
        if size != mode.record_size or offsets != mode.field_offsets(swapped=swapped):
            raise ValueError(
                f"{path}: unexpected record size or offsets {size}, {offsets}"
            )
    return {
        "bits": mode.bits,
        "machine": mode.machine,
        "address_size": mode.word_bytes,
        "record_size": size,
        "field_offsets": offsets,
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }


def link_diagnostics(source: Mode, target: Mode) -> list[str]:
    if source == target:
        return []
    expected = [
        f"{source.linker_architecture} architecture of input file `provider.o' is "
        f"incompatible with {target.linker_architecture} output"
    ]
    if source.bits != target.bits:
        expected.append(
            f"provider.o: file class ELFCLASS{source.bits} incompatible with ELFCLASS{target.bits}"
        )
    expected.extend(
        (
            "final link failed: file in wrong format",
            "collect2: error: ld returned 1 exit status",
        )
    )
    return expected


def link_diagnostic_lines(stderr: str) -> list[str]:
    return _BFD_PREFIX.sub("", stderr).splitlines()


def _build_provider(
    work: Path, cc: str, profile: Profile, directory: Path, *, swapped: bool
) -> tuple[Path | None, dict[str, Any]]:
    directory.mkdir(parents=True)
    obj = directory / "provider.o"
    result = run(
        [
            cc,
            *profile.compile_flags,
            *_source_flags(profile.language),
            "-O2",
            "-gdwarf-5",
            "-gno-record-gcc-switches",
            f"-fdebug-prefix-map={work}=/abiforge/x86-multilib",
            "-fPIC",
            *(["-DREORDER_FIELDS"] if swapped else []),
            "-c",
            "provider.c",
            "-o",
            obj,
        ],
        work,
    )
    if result.stdout or result.stderr:
        raise ValueError(
            f"{profile.name}: unexpected compilation output: {result.stderr}"
        )
    mode = MODES[profile.compile_mode]
    object_observation = inspect_provider(
        obj, mode, "ET_REL", language=profile.language, swapped=swapped
    )
    library = directory / LIBRARY
    result = run(
        [cc, *shared_flags(profile.link_flags), obj.name, "-o", library.name],
        directory,
        check=False,
    )
    diagnostics = link_diagnostic_lines(result.stderr)
    expected = link_diagnostics(mode, MODES[profile.link_mode])
    if (
        result.stdout
        or diagnostics != expected
        or result.returncode != int(not profile.link_accepted)
        or library.exists() != profile.link_accepted
    ):
        raise ValueError(
            f"{profile.name}: unexpected link result {result.returncode}: {result.stderr}"
        )
    link = {"exit": result.returncode, "diagnostics": diagnostics}
    if not profile.link_accepted:
        return None, {"object": object_observation, "link": link, "library": None}
    if dynamic_symbols(library, "--defined-only").keys() != {SYMBOL}:
        raise ValueError(f"{library}: expected a single scoring export")
    return library, {
        "object": object_observation,
        "link": link,
        "library": inspect_provider(
            library, mode, "ET_DYN", language=profile.language, swapped=swapped
        ),
    }


def execute_client(path: Path, directory: Path, expected: int) -> dict[str, Any]:
    try:
        result = subprocess.run(
            [path],
            cwd=directory,
            env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(directory)},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except OSError as exc:
        if exc.errno in {errno.ENOEXEC, errno.ENOENT}:
            return {"status": "exec-refused", "errno": errno.errorcode[exc.errno]}
        raise
    if result.returncode != expected or result.stdout or result.stderr:
        raise ValueError(f"{path}: expected client exit {expected}, got {result}")
    return {"status": "executed", "exit": result.returncode}


def freeze_clients(work: Path, cc: str) -> tuple[dict[str, Path], dict[str, Any]]:
    clients, controls = {}, {}
    for flag, mode in MODES.items():
        directory = work / "clients" / flag
        profile = Profile("c", (flag,), (flag,))
        library, _ = _build_provider(work, cc, profile, directory, swapped=False)
        if library is None:
            raise ValueError(f"{flag}: the original provider did not link")
        client, probe = directory / "client", directory / "probe"
        entry = [
            cc,
            flag,
            *_source_flags("c"),
            "-O2",
            "-fno-pie",
            "-fno-stack-protector",
            "-nostdlib",
            "-fuse-ld=bfd",
            "-no-pie",
            "-Wl,-e,_start",
            "-Wl,--build-id=none",
            "client.c",
        ]
        run([*entry, "-x", "none", library, "-o", client], work)
        run([*entry, "-DMULTILIB_PROBE", "-static", "-o", probe], work)
        with probe.open("rb") as stream:
            elf = ELFFile(stream)
            _require_elf(probe, elf, mode, "ET_EXEC")
            if any(
                segment["p_type"] in {"PT_INTERP", "PT_DYNAMIC"}
                for segment in elf.iter_segments()
            ):
                raise ValueError(
                    f"{probe}: the kernel probe must be a static executable"
                )
        with client.open("rb") as stream:
            elf = ELFFile(stream)
            _require_elf(client, elf, mode, "ET_EXEC")
            (interpreter,) = [
                seg.get_interp_name()
                for seg in elf.iter_segments()
                if isinstance(seg, InterpSegment)
            ]
            dynamic = elf.get_section_by_name(".dynamic")
            if not isinstance(dynamic, DynamicSection) or [
                getattr(tag, "needed", None) for tag in dynamic.iter_tags("DT_NEEDED")
            ] != [LIBRARY]:
                raise ValueError(
                    f"{client}: expected only the frozen provider dependency"
                )
        if dynamic_symbols(client, "--undefined-only").keys() != {SYMBOL}:
            raise ValueError(f"{client}: expected only the original accessor import")
        kernel = execute_client(probe, directory, 19)
        runtime = execute_client(client, directory, 24)
        interpreter_present = Path(interpreter).is_file()
        executable = kernel["status"] == "executed" and interpreter_present
        if (
            executable != (runtime["status"] == "executed")
            or (kernel["status"] == "exec-refused" and kernel["errno"] != "ENOEXEC")
            or (flag == "-m64" and not executable)
        ):
            raise ValueError(
                f"{flag}: inconsistent kernel, interpreter or loader probe {kernel}, {runtime}"
            )
        clients[flag] = client
        controls[flag] = {
            "kernel": kernel,
            "interpreter": interpreter,
            "interpreter_present": interpreter_present,
            "baseline": runtime,
            "client_sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
        }
    return clients, controls


def check_layout(old: Path, new: Path) -> dict[str, Any]:
    checked = CHECKER.judge(binary_snapshot(old, "old"), binary_snapshot(new, "new"))
    findings = sorted((f.kind, f.symbol, f.impact or "") for f in checked.findings)
    expected = [
        ("SONAME_BUMP_RECOMMENDED", "DT_SONAME", "COMPATIBLE"),
        ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
        ("TYPE_FIELD_OFFSET_CHANGED", _RECORD, "BREAKING"),
    ]
    if checked.verdict != "BREAKING" or findings != expected:
        raise ValueError(
            f"{new}: unexpected ABI verdict or findings: {checked.verdict}, {findings}"
        )
    return {"verdict": checked.verdict, "findings": findings}


def _observe(
    work: Path,
    cc: str,
    profile: Profile,
    clients: dict[str, Path],
    controls: dict[str, Any],
) -> dict[str, Any]:
    compiler = _observe_compiler(work, cc, profile)
    directory = work / "profiles" / profile.name
    old, before = _build_provider(
        work, cc, profile, directory / "original", swapped=False
    )
    new, after = _build_provider(work, cc, profile, directory / "swapped", swapped=True)
    observation = {
        "compiler": compiler,
        "original": before,
        "swapped": after,
        "client": None,
        "checker": None,
    }
    if old is not None and new is not None:
        client = clients[profile.compile_mode]
        original = execute_client(client, old.parent, 24)
        swapped = execute_client(client, new.parent, 34)
        baseline = controls[profile.compile_mode]["baseline"]
        expected = (
            {"status": "executed", "exit": 34}
            if baseline["status"] == "executed"
            else baseline
        )
        if original != baseline or swapped != expected:
            raise ValueError(
                f"{profile.name}: client did not reproduce the runtime control"
            )
        observation["client"] = {"original": original, "swapped": swapped}
        observation["checker"] = check_layout(old, new)
    return {
        "flags": profile.flags,
        "stage_flags": {"compile": profile.compile_flags, "link": profile.link_flags},
        "observation": observation,
    }


def _public_checks(work: Path, cover: dict[Profile, Profile]) -> dict[str, Any]:
    def library(flag: str, side: str) -> Path:
        profile = cover[Profile("c", (flag,), (flag,))]
        return work / "profiles" / profile.name / side / LIBRARY

    return public_controls(
        work,
        (
            *(
                (
                    flag[1:] + "_layout",
                    library(flag, "original"),
                    library(flag, "swapped"),
                )
                for flag in MODES
            ),
            ("i386_to_x32", library("-m32", "original"), library("-mx32", "original")),
            ("lp64_to_x32", library("-m64", "original"), library("-mx32", "original")),
        ),
    )


def prepare_fixture(work: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    (work / "packet.h").write_text(_HEADER)
    (work / "provider.c").write_text(_PROVIDER)
    (work / "client.c").write_text(_CLIENT)


def replay(work: Path, cc: str = "g++", *, compact: bool = False) -> dict[str, Any]:
    cc, compiler, target = native_gcc(cc)
    work = work.resolve()
    prepare_fixture(work)
    clients, controls = freeze_clients(work, cc)
    cover = minimum_cover()
    representatives = dict.fromkeys(cover.values())
    rows = {
        profile.name: _observe(work, cc, profile, clients, controls)
        for profile in (representatives if compact else cover)
    }
    for profile, representative in cover.items():
        if (
            profile.name in rows
            and rows[profile.name]["observation"]
            != rows[representative.name]["observation"]
        ):
            raise ValueError(
                f"{profile.name}: observation differs from {representative.name}"
            )
    if len(
        {
            json.dumps(rows[p.name]["observation"], sort_keys=True)
            for p in representatives
        }
    ) != len(representatives):
        raise ValueError("two compact profiles produced identical observations")
    return {
        "compiler": compiler,
        "target": target,
        "mode": "compact" if compact else "reference",
        "controls": {
            "clients": controls,
            "public_comparisons": _public_checks(work, cover),
        },
        "rows": rows,
        "certificate": {
            "profile_to_representative": {p.name: r.name for p, r in cover.items()},
            "minimum_replacements": len(representatives),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="g++")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = replay(Path(tmp), args.cc, compact=args.compact)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
