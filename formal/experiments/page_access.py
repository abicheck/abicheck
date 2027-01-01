# SPDX-License-Identifier: Apache-2.0
"""Check a versioned ELF pointer read on either side of a page boundary.

python -B -m formal.experiments.page_access --out /tmp/pages --compiler gcc

Linux x86-64, glibc, 4096-byte pages. The frozen client and two-word probe
run unchanged, with normal page permissions. A separate RTLD_NOW probe
changes one whole page after binding, then calls the same machine code.
The unaligned accesses describe x86 instructions, not portable C semantics.
Only fresh fixtures run. With --check-lean, malformed inputs go to Lean only.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import signal
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from elftools.elf.elffile import ELFFile

from . import data_relocation as data, needed_graph as graph
from .data_relocation import LEFT, RIGHT, SHARED

SLOT = 8192
BOUNDARY = 12288
MODES = ("open", "protectData", "unmapData", "protectSlot", "unmapSlot")


@dataclass(frozen=True)
class Case:
    name: str
    addend: int
    bss: bool


CASES = tuple(
    Case(f"{kind}{i}", BOUNDARY - 4 + i, kind == "bss")
    for kind in ("file", "bss")
    for i in range(6)
)

# Address bases are written before the call. The handler uses only
# async-signal-safe operations and exits after reporting the kernel's fault.
PROBE = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <signal.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <ucontext.h>
#include <unistd.h>

struct Pair { unsigned first, second; };
typedef unsigned (*reader)(const struct Pair *);

static void fault(int sig, siginfo_t *info, void *ctx) {
    ucontext_t *uc = ctx;
    uint64_t result[] = {sig, info->si_code, (uintptr_t)info->si_addr,
                         uc->uc_mcontext.gregs[REG_RIP]};
    if (write(1, result, sizeof result) != sizeof result) _exit(90);
    _exit(128 + sig);
}

int main(int argc, char **argv) {
    if (argc != 3 || sysconf(_SC_PAGESIZE) != 4096) return 91;
    void *left = dlopen("libleft.so.1", RTLD_NOW);
    void *right = dlopen("libright.so.1", RTLD_NOW);
    if (!left || !right) return 92;
    reader a = (reader)dlvsym(left, "read_a", "TAG_1.0");
    reader b = (reader)dlvsym(right, "read_b", "TAG_1.0");
    void *slot = dlvsym(left, "slot", "TAG_1.0");
    Dl_info owner;
    if (!a || !b || !slot || !dladdr(slot, &owner)) return 93;
    uintptr_t base = (uintptr_t)owner.dli_fbase, pointer;
    memcpy(&pointer, slot, sizeof pointer);
    if ((uintptr_t)slot != base + 8192 || pointer != base + strtoul(argv[2], 0, 10))
        return 94;

    struct sigaction action = {0};
    action.sa_sigaction = fault;
    action.sa_flags = SA_SIGINFO;
    sigemptyset(&action.sa_mask);
    if (sigaction(SIGSEGV, &action, 0)) return 95;
    uint64_t bases[] = {base, (uintptr_t)a};
    if (write(1, bases, sizeof bases) != sizeof bases) return 96;
    const char *mode = argv[1];
    void *page = (void *)(base + (strstr(mode, "Slot") ? 8192 : 12288));
    if (!strncmp(mode, "protect", 7) && mprotect(page, 4096, PROT_NONE)) return 97;
    if (!strncmp(mode, "unmap", 5) && munmap(page, 4096)) return 98;
    const struct Pair p = {7, 11};
    uint32_t values[2];
    values[0] = a(&p);
    values[1] = b(&p);
    if (write(1, values, sizeof values) != sizeof values) _exit(99);
    _exit(0);
}
"""


def build(root: Path, compiler: str, std: str) -> None:
    with TemporaryDirectory() as temp:
        src = Path(temp)
        data.build(src, compiler, std)
        for name in ("client", "probe", "TAG_1.0"):
            shutil.copy2(src / name, root / name)
        for case in CASES:
            directory = root / case.name
            directory.mkdir()
            for name in (LEFT, RIGHT):
                shutil.copy2(src / "baseline" / name, directory / name)
            final = (
                ".bss\n    .zero 4096"
                if case.bss
                else ".byte 0x55,0x64,0x73,0x82,0x91\n    .zero 4091"
            )
            source = directory / "owner.s"
            source.write_text(
                f""".data
.p2align 3
.globl slot
.type slot,@object
.size slot,8
slot:
.Lstart:
    .quad .Lstart+{case.addend - SLOT}
    .zero 4084
    .byte 0x07,0x26,0x35,0x44
    {final}
.section .note.GNU-stack,"",@progbits
""",
                encoding="ascii",
            )
            obj = src / "owner.o"
            subprocess.run([compiler, "-c", source, "-o", obj], check=True)
            subprocess.run(
                [
                    *graph.LINK,
                    "-shared",
                    "-soname",
                    SHARED,
                    "--version-script",
                    root / "TAG_1.0",
                    "-o",
                    directory / SHARED,
                    obj,
                ],
                check=True,
            )
    helper = root / "page.c"
    helper.write_text(PROBE, encoding="ascii")
    # Keep the auxiliary signal recorder fixed across both reader languages.
    cc = {"g++": "gcc", "clang++": "clang"}.get(compiler, compiler)
    subprocess.run(
        [cc, "-std=c17", "-O2", helper, "-o", root / "page", "-ldl"],
        check=True,
    )


def owner(path: Path, case: Case) -> dict[str, Any]:
    """Verify the single slot, the exact page layout and the loaded word."""
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        ro, rw = elf.iter_segments(type="PT_LOAD")
        loads = [
            tuple(
                s[k]
                for k in (
                    "p_offset",
                    "p_vaddr",
                    "p_filesz",
                    "p_memsz",
                    "p_flags",
                    "p_align",
                )
            )
            for s in (ro, rw)
        ]
        [rela] = elf.get_section_by_name(".rela.dyn").iter_relocations()
        symbol = elf.get_section_by_name(".dynsym").get_symbol(1)
        versions = elf.get_section_by_name(".gnu.version")
        defs = [
            (v["vd_ndx"], a.name)
            for v, aux in elf.get_section_by_name(".gnu.version_d").iter_versions()
            for a in aux
        ]
        size = 0x1140 if case.bss else 0x2140
        if (
            loads
            != [(0, 0, 0x230, 0x230, 4, 4096), (0xEC0, 0x1EC0, size, 0x2140, 6, 4096)]
            or (symbol.name, symbol["st_value"], symbol["st_size"]) != ("slot", SLOT, 8)
            or symbol["st_info"]["type"] != "STT_OBJECT"
            or versions.get_symbol(1)["ndx"] != 2
            or defs != [(1, SHARED), (2, "TAG_1.0")]
            or (rela["r_offset"], rela["r_info"], rela["r_addend"])
            != (SLOT, 8, case.addend)
        ):
            raise ValueError(f"{path}: unexpected owner layout or relocation")
        memory = rw.data() + bytes(rw["p_memsz"] - size)
        start = BOUNDARY - 4 - rw["p_vaddr"]
        region = bytes.fromhex("07263544") + (
            bytes(5) if case.bss else bytes.fromhex("5564738291")
        )
        if memory[start : start + 9] != region:
            raise ValueError(f"{path}: unexpected boundary bytes")
        word = struct.unpack_from("<I", memory, case.addend - rw["p_vaddr"])[0]
    return dict(
        sha256=graph.identity(path),
        symbol="slot",
        version="TAG_1.0",
        value=SLOT,
        relocation="RELATIVE",
        addend=case.addend,
        filesz=size,
        memsz=0x2140,
        word=word,
        slots={},
        needed=[],
    )


def run_mode(root: Path, case: Case, mode: str) -> dict[str, Any]:
    """Normalize the helper's raw siginfo/ucontext before saving any output."""
    result = subprocess.run(
        [root / "page", mode, str(case.addend)],
        env={"LC_ALL": "C", "LD_LIBRARY_PATH": str(root / case.name)},
        capture_output=True,
        timeout=5,
        check=False,
    )
    if result.returncode == 0 and len(result.stdout) == 24:
        return dict(values=list(struct.unpack_from("<II", result.stdout, 16)))
    if result.returncode != 128 + signal.SIGSEGV or len(result.stdout) != 48:
        raise ValueError(
            f"{case.name}/{mode}: helper failed ({result.returncode}): {result.stderr!r}"
        )
    base, reader, signum, code, addr, pc = struct.unpack("<6Q", result.stdout)
    if signum != signal.SIGSEGV or code not in (1, 2):
        raise ValueError(f"{case.name}/{mode}: unexpected signal {signum} code {code}")
    return dict(
        signal="SIGSEGV",
        si_code="SEGV_MAPERR" if code == 1 else "SEGV_ACCERR",
        si_addr=addr - base,
        rip=pc - reader,
    )


def expected(
    case: Case, modes: dict[str, Any], values: list[int], status: int
) -> dict[str, Any]:
    replies = {}
    for mode in MODES:
        event = modes[mode]
        slot = mode.endswith("Slot")
        if mode == "open" or not slot and case.addend + 4 <= BOUNDARY:
            if event != {"values": values}:
                raise ValueError(
                    f"{case.name}/{mode}: expected successful read, got {event}"
                )
            replies[mode] = dict(status="returned", values=values, exit=status)
        else:
            protected = mode.startswith("protect")
            if event != dict(
                signal="SIGSEGV",
                si_code="SEGV_ACCERR" if protected else "SEGV_MAPERR",
                si_addr=SLOT if slot else max(BOUNDARY, case.addend),
                rip=7 if slot else 10,
            ):
                raise ValueError(f"{case.name}/{mode}: unexpected fault {event}")
            replies[mode] = dict(
                status="fault",
                pc=event["rip"],
                offset=event["si_addr"],
                index=event["si_addr"] - (SLOT if slot else case.addend),
                reason="protected" if protected else "unmapped",
            )
    return replies


def observation(root: Path, case: Case, native: int, probe_exit: int) -> dict[str, Any]:
    directory = root / case.name
    basic = data.Case(case.name)
    files = {
        "client": data.facts(root / "client", basic),
        LEFT: data.facts(directory / LEFT, basic),
        RIGHT: data.facts(directory / RIGHT, basic),
        SHARED: owner(directory / SHARED, case),
    }
    probe = data.facts(root / "probe", basic)
    trace = data.trace(directory / "loader.log", basic, files)
    if data.trace(directory / "probe.log", basic, {**files, "client": probe}) != trace:
        raise ValueError(f"{directory}: client and probe bound differently")
    values = list(struct.unpack("<II", (directory / "probe.bin").read_bytes()))
    if (
        probe_exit
        or values != [files[SHARED]["word"], 11]
        or native != (16 * values[0] + 11) % 256
        or [p[:3] for p in trace["patches"]]
        != [
            [LEFT, "slot", SHARED],
            ["client", "read_a", LEFT],
            ["client", "read_b", RIGHT],
        ]
    ):
        raise ValueError(f"{directory}: unexpected values, exit or bindings")
    modes = json.loads((directory / "modes.json").read_text(encoding="utf-8"))
    return dict(
        case=case.name,
        files=files,
        probe=probe,
        helper=graph.identity(root / "page"),
        native_exit=native,
        probe_exit=probe_exit,
        **trace,
        modes=modes,
        expected=expected(case, modes, values, native),
    )


def recheck(root: Path, case: Case) -> dict[str, Any]:
    """Revalidate native evidence without running any supplied binary."""
    path = root / case.name / "receipt.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    checked = observation(root, case, saved["native_exit"], saved["probe_exit"])
    if saved != json.loads(json.dumps(checked)):
        raise ValueError(f"{path}: changed files or native observations")
    return saved


def inspect(root: Path, directory: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "PageInspect.lean",
            "--",
            root / "client",
            directory / LEFT,
            directory / RIGHT,
            directory / SHARED,
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        env={k: v for k, v in os.environ.items() if not k.startswith("LD_")},
        capture_output=True,
        text=True,
        check=False,
        timeout=90,
    )


def controls(root: Path) -> None:
    """Check malformed records as inert Lean inputs only."""
    original = root / "file2"
    with (original / SHARED).open("rb") as stream:
        elf = ELFFile(stream)
        addend = elf.get_section_by_name(".rela.dyn")["sh_offset"] + 16
    with (original / LEFT).open("rb") as stream:
        elf = ELFFile(stream)
        reader = elf.get_section_by_name(".dynsym").get_symbol_by_name("read_a")[0]
        opcode = next(elf.address_offsets(reader["st_value"] + 10))
    rows = []
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        for name in (LEFT, RIGHT, SHARED):
            (directory / name).write_bytes((original / name).read_bytes())
        owner_bytes = (original / SHARED).read_bytes()
        reader_bytes = (original / LEFT).read_bytes()
        if reader_bytes[opcode : opcode + 2] != b"\x8b\x00":
            raise ValueError("expected MOV at read_a+10")
        for test, name, offset, fmt, value in (
            ("overlapping_slot", SHARED, addend, "<Q", SLOT + 4),
            ("word_past_end", SHARED, addend, "<Q", 16381),
            ("oversized_rw", SHARED, 64 + 56 + 40, "<Q", 0x2141),
            ("unsupported_instruction", LEFT, opcode, "B", 0x90),
        ):
            (directory / SHARED).write_bytes(owner_bytes)
            bad = bytearray((original / name).read_bytes())
            struct.pack_into(fmt, bad, offset, value)
            (directory / name).write_bytes(bad)
            result = inspect(root, directory)
            if (
                result.returncode != 1
                or result.stdout
                or not result.stderr.startswith("unsupported")
            ):
                raise ValueError(f"{test}: expected unsupported, got {result}")
            rows.append(
                dict(
                    test=test,
                    file=name,
                    offset=offset,
                    value=value,
                    stderr=result.stderr.strip(),
                )
            )
    data.write_json(root / "controls.json", rows)


def campaign(
    root: Path, compiler: str, std: str, check_lean: bool
) -> list[dict[str, Any]]:
    if any(ch in str(root) for ch in ":;\n$"):
        raise ValueError("use a temporary path without loader separators or tokens")
    build(root, compiler, std)
    rows = []
    for case in CASES:
        directory = root / case.name
        owner(directory / SHARED, case)
        native = data.run(root / "client", directory)
        probe = data.run(root / "probe", directory)
        modes = {mode: run_mode(root, case, mode) for mode in MODES}
        data.write_json(directory / "modes.json", modes)
        row = observation(root, case, native, probe)
        data.write_json(directory / "receipt.json", row)
        data.write_json(directory / "expected.json", row["expected"])
        if check_lean:
            result = inspect(root, directory)
            predictions = json.loads(result.stdout) if not result.returncode else {}
            if {mode: predictions.get(mode) for mode in MODES} != row["expected"]:
                raise ValueError(
                    f"{case.name}: expected {row['expected']}, got {result}"
                )
            (directory / "lean.json").write_text(result.stdout, encoding="utf-8")
        rows.append(row)
    if check_lean:
        controls(root)
    report = dict(
        standard=std,
        compiler=subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        linker=subprocess.check_output(
            [graph.LINK[0], "--version"], text=True
        ).splitlines()[0],
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        checked_lean=check_lean,
        cases=rows,
    )
    data.write_json(root / "receipt.json", report)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    parser.add_argument("--check-lean", action="store_true")
    args = parser.parse_args()
    cpp = "clang++" if args.compiler == "clang" else "g++"
    results = {}
    for std, cc in (("c17", args.compiler), ("c++17", cpp)):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            results[std] = campaign(root, cc, std, args.check_lean)
            shutil.copytree(root, args.out / std, dirs_exist_ok=True)
    if results["c17"] != results["c++17"]:
        raise ValueError("C and C++ images or observations differ")
    print(
        f"{len(CASES)} page fixtures × {len(MODES)} modes per language (C17 and C++17)"
    )


if __name__ == "__main__":
    main()
