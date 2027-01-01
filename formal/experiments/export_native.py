# SPDX-License-Identifier: Apache-2.0
"""Read a versioned object exported by a DSO from an unchanged SysV client.

python -B -m formal.experiments.export_native --out /tmp/export
python -B -m formal.experiments.export_native --replay /tmp/export

GNU ld links all images. GNU strip removes section metadata, including a
compiler-dependent alignment on .rodata. The actual loads and object bytes
are checked before execution. Only freshly compiled fixed fixtures run.
Mixed releases exercise the binary boundary. A read in a load's zero
padding after a shrunk symbol is deliberately classified as out of bounds.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import struct
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

from elftools.elf.elffile import ELFFile

from . import record_native as record
from .header_native import BUILDS, check, run, sha
from .needed_graph import LINK

SONAME = "libpair.so.1"
CLIENT = record.CLIENT
WIDE = record.WIDE
LAYOUTS = {
    **record.LAYOUTS,
    "hidden": (4, 11, 7),
    "sibling": (0, 7, WIDE),
    "zero": (4, 0, 11),
    "small": (0, 7, None),
    "version": record.LAYOUTS["first"],
    "symbol": record.LAYOUTS["first"],
}
SOURCES = {
    name: record.header(off, x, y)
    if y is not None
    else b"struct Inner { int x; };\nstruct Pair { struct Inner inner; };\n"
    b"static const struct Pair pair = { { 7 } };\n#define LOCAL\n"
    for name, (off, x, y) in LAYOUTS.items()
}
START = b""".text
.globl _start
.type _start, @function
_start:
    call read_pair
    mov %eax, %edi
    mov $60, %eax
    syscall
.size _start, .-_start
.section .note.GNU-stack,"",@progbits
"""
# Baseline, observed frozen client, rebuilt. Shrunk reads are incidental:
# offset 4 is in a mapped page but outside the exported four-byte object.
CASES = {
    "matched": ("first", "first", (7, 7, 7), "returned"),
    "reorder": ("first", "second", (7, 11, 7), "returned"),
    "changed": ("first", "same", (7, 11, 11), "returned"),
    "both": ("first", "highSecond", (7, 7, WIDE), "returned"),
    "masked": ("same", "sameSecond", (11, 11, 11), "returned"),
    "reversedFields": ("second", "first", (7, 11, 7), "returned"),
    "wide": ("high", "first", (WIDE, 7, 7), "returned"),
    "wideFrozen": ("highSecond", "high", (WIDE, 7, WIDE), "returned"),
    "hidden": ("first", "hidden", (7, 7, 11), "returned"),
    "sibling": ("first", "sibling", (7, 7, 7), "returned"),
    "exposed": ("second", "sibling", (7, WIDE, 7), "returned"),
    "shrink": ("second", "small", (7, 0, 7), "shrunk"),
    "highZero": ("zero", "small", (0, 0, 7), "shrunk"),
    "grow": ("small", "second", (7, 11, 7), "returned"),
    "version": ("first", "version", (7, None, 7), "version"),
    "symbol": ("first", "symbol", (7, None, 7), "symbol"),
    "safeSmall": ("first", "small", (7, 7, 7), "returned"),
    "unsafeSmall": ("hidden", "small", (11, 0, 7), "shrunk"),
    "otherReader": ("hidden", "sibling", (11, WIDE, 7), "returned"),
}


class Export(NamedTuple):
    name: str
    client: bytes
    old: bytes
    new: bytes
    oldApp: bytes
    newApp: bytes
    oldLib: bytes
    newLib: bytes
    baseline: int
    frozen: int | None
    rebuilt: int
    status: str

    @property
    def a(self) -> str:
        return CASES[self.name][0]

    @property
    def b(self) -> str:
        return CASES[self.name][1]


def adapters(
    raw: bytes, symbol: str = "pair", version: str = "TAG_1.0"
) -> dict[str, bytes]:
    types, obj = raw.split(b"static const ")
    init, marker = obj.split(b"#define LOCAL\n")
    check(
        not marker and symbol in ("pair", "lost") and version in ("TAG_1.0", "TAG_2.0"),
        raw,
    )
    # The preceding extern also gives the namespace-scope const object in
    # C++ external linkage. The optional GNU asm label changes its ELF name.
    alias = b' __asm__("lost")' if symbol == "lost" else b""
    return {
        "decl.h": types + b"extern const struct Pair pair" + alias + b";\n",
        "lib.c": b'#include "decl.h"\nconst ' + init,
        "read.c": b'#include "decl.h"\n#ifdef __cplusplus\nextern "C"\n#endif\n'
        b"int read_pair(void) { return pair.inner.x; }\n",
        "map": f"{version} {{ global: {symbol}; local: *; }};\n".encode("ascii"),
    }


def contract(name: str) -> tuple[str, str]:
    return (
        "lost" if name == "symbol" else "pair",
        "TAG_2.0" if name == "version" else "TAG_1.0",
    )


def adapter(name: str) -> dict[str, bytes]:
    return adapters(SOURCES[name], *contract(name))


PROBE = b"""#include "config.h"
#include <stddef.h>
#include <stdio.h>
int main(void) {
    printf("%zu %zu %d\\n", sizeof pair, offsetof(struct Pair, inner) +
           offsetof(struct Inner, x), pair.inner.x);
    return 0;
}
"""
COMMON = {"start.s": START, "client.c": CLIENT, "probe.c": PROBE}
FLAGS = [
    "-pedantic-errors",
    "-fPIC",
    "-O2",
    "-fno-ident",
    "-fcf-protection=none",
    "-fno-asynchronous-unwind-tables",
    "-fno-unwind-tables",
]
RUNS = sorted({p for a, b, _, _ in CASES.values() for p in record.combinations(a, b)})


def sources(name: str) -> dict[str, bytes]:
    return {"config.h": SOURCES[name], **adapter(name)}


def inspect(name: str, app: bytes, lib: bytes) -> None:
    """Read sectionless GNU images via program headers and dynamic symbols."""
    off, x, y = LAYOUTS[name]
    symbol, version = contract(name)
    exe, dso = (ELFFile(BytesIO(raw)) for raw in (app, lib))
    for elf, kind, flags in ((exe, "ET_EXEC", [5, 6]), (dso, "ET_DYN", [4, 6])):
        check(elf["e_type"] == kind and elf.num_sections() == 0, name)
        check([h["p_flags"] for h in elf.iter_segments("PT_LOAD")] == flags, name)
    (imports,) = exe.iter_segments("PT_DYNAMIC")
    (owner,) = dso.iter_segments("PT_DYNAMIC")
    check([t.needed for t in imports.iter_tags("DT_NEEDED")] == [SONAME], name)
    check([t.soname for t in owner.iter_tags("DT_SONAME")] == [SONAME], name)
    check(
        not owner.get_relocation_tables() and not list(owner.iter_tags("DT_NEEDED")),
        name,
    )
    tables = imports.get_relocation_tables()
    check(tables.keys() == {"RELA"}, name)
    (rel,) = tables["RELA"].iter_relocations()
    check(rel["r_info_type"] == 6 and rel["r_addend"] == 0, "not R_X86_64_GLOB_DAT")
    ref = imports.get_symbol(rel["r_info_sym"])
    check(
        ref.name == symbol and ref["st_size"] == 0 and ref["st_shndx"] == "SHN_UNDEF",
        name,
    )
    symbols = {s.name: s for s in owner.iter_symbols()}
    check(symbols.keys() == {"", symbol, version}, name)
    obj = symbols[symbol]
    for sym in (ref, obj):
        check(
            sym["st_info"]["type"] == "STT_OBJECT"
            and sym["st_info"]["bind"] == "STB_GLOBAL",
            name,
        )
    words = (x,) if y is None else (y, x) if off else (x, y)
    data = struct.pack("<" + "i" * len(words), *words)
    addr = obj["st_value"]
    ro = next(dso.iter_segments("PT_LOAD"))
    check(ro["p_offset"] == ro["p_vaddr"] == 0 and addr + 8 <= ro["p_filesz"], name)
    check(
        obj["st_size"] == len(data) and lib[addr : addr + 8] == data.ljust(8, b"\0"),
        name,
    )
    # The entry calls the local PIC reader. Follow its RIP-relative GOT access.
    pc = exe["e_entry"]
    (start,) = exe.address_offsets(pc, 14)
    check(
        app[start] == 0xE8
        and app[start + 5 : start + 14] == bytes.fromhex("89c7 b83c000000 0f05"),
        name,
    )
    target = pc + 5 + struct.unpack_from("<i", app, start + 1)[0]
    mov = bytes.fromhex("8b4004 c3" if off else "8b00 c3")
    (reader,) = exe.address_offsets(target, 7 + len(mov))
    check(
        app[reader : reader + 3] == bytes.fromhex("488b05")
        and app[reader + 7 : reader + 7 + len(mov)] == mov,
        name,
    )
    got = target + 7 + struct.unpack_from("<i", app, reader + 3)[0]
    (pos,) = exe.address_offsets(got, 8)
    check(got == rel["r_offset"] and app[pos : pos + 8] == bytes(8), name)


def compile_one(cc: str, std: str, name: str, out: Path) -> tuple[bytes, bytes, int]:
    out.mkdir(parents=True)
    with TemporaryDirectory() as temp:
        tmp = Path(temp)
        for key, data in (COMMON | sources(name)).items():
            (tmp / key).write_bytes(data)

        def invoke(*cmd: str) -> bytes:
            result = run(list(cmd), tmp)
            check(result.returncode == 0 and not result.stderr, (cmd, result.stderr))
            return result.stdout

        cpp = std == "c++17"
        flags = [cc, "-std=" + std, "-x", "c++" if cpp else "c", *FLAGS]
        if cpp:
            flags.extend(["-fno-rtti", "-fno-exceptions"])
        invoke(*flags, "client.c", "-o", "client")
        direct = run(["./client"], tmp)
        check(not direct.stdout and not direct.stderr, name)
        invoke(*flags, "probe.c", "-o", "client")
        (out / "layout.log").write_bytes(invoke("./client"))
        invoke(*flags, "-c", "lib.c", "-o", "lib.o")
        invoke(*flags, "-c", "read.c", "-o", "read.o")
        invoke("as", "--64", "start.s", "-o", "start.o")
        invoke(
            *LINK,
            "-shared",
            "-soname",
            SONAME,
            "--version-script",
            "map",
            "-o",
            SONAME,
            "lib.o",
        )
        invoke(
            *LINK,
            "--dynamic-linker",
            "/lib64/ld-linux-x86-64.so.2",
            "-o",
            "app",
            "start.o",
            "read.o",
            SONAME,
        )
        # GCC and Clang disagree on sh_addralign for .rodata. Only the ELF
        # section directory fields and non-loadable suffix may change here.
        artifacts = (tmp / "app", tmp / SONAME)
        linked = [path.read_bytes() for path in artifacts]
        invoke("strip", "--strip-section-headers", "app", SONAME)
        app, lib = (path.read_bytes() for path in artifacts)
        for before, after in zip(linked, (app, lib), strict=True):
            check(
                len(after) == 4096
                and before[:40] == after[:40]
                and before[48:58] == after[48:58]
                and before[64:4096] == after[64:],
                name,
            )
        inspect(name, app, lib)
        return app, lib, direct.returncode


def execute(folder: Path, app: bytes, lib: bytes, tracer: str) -> int:
    folder.mkdir(parents=True)
    with TemporaryDirectory(dir="/tmp") as temp:
        cwd = Path(temp)
        (cwd / "app").write_bytes(app)
        (cwd / SONAME).write_bytes(lib)
        (cwd / "app").chmod(0o500)
        (cwd / SONAME).chmod(0o400)
        result = subprocess.run(
            [
                tracer,
                "-qq",
                "-e",
                "trace=exit,exit_group",
                "-o",
                "exit.log",
                "-E",
                "LD_DEBUG=versions,bindings",
                "-E",
                "LD_LIBRARY_PATH=.",
                "./app",
            ],
            cwd=cwd,
            env={"LC_ALL": "C"},
            capture_output=True,
            timeout=15,
        )
        check(not result.stdout and 0 <= result.returncode < 256, result.stderr)
        check(
            (cwd / "app").read_bytes() == app and (cwd / SONAME).read_bytes() == lib,
            folder,
        )
        (folder / "loader.log").write_bytes(result.stderr)
        (folder / "exit.log").write_bytes((cwd / "exit.log").read_bytes())
        return result.returncode


def capture(root: Path) -> None:
    tracer = shutil.which("strace")
    if tracer is None:
        raise RuntimeError("strace is required for full exit arguments")
    check(
        platform.system() == "Linux"
        and platform.machine() == "x86_64"
        and os.sysconf("SC_PAGE_SIZE") == 4096,
        "requires Linux x86-64 with 4 KiB pages",
    )
    root.mkdir(parents=True)
    (root / "images").mkdir()
    for key, data in COMMON.items():
        (root / key).write_bytes(data)
    for name in LAYOUTS:
        folder = root / "inputs" / name
        folder.mkdir(parents=True)
        for key, data in sources(name).items():
            (folder / key).write_bytes(data)
    builds = {}
    for label, (cc, std) in BUILDS.items():
        base = root / label
        built = {k: compile_one(cc, std, k, base / k) for k in LAYOUTS}
        outputs = {}
        for key, (app, lib, direct) in built.items():
            for raw in (app, lib):
                path = root / "images" / sha(raw)
                if not path.exists():
                    path.write_bytes(raw)
                check(path.read_bytes() == raw, path)
            outputs[key] = [sha(app), sha(lib), direct]
        exits = {
            f"{a}/{b}": execute(base / "runs" / a / b, built[a][0], built[b][1], tracer)
            for a, b in RUNS
        }
        builds[label] = dict(
            compiler=run([cc, "--version"], base).stdout.decode().splitlines()[0],
            outputs=outputs,
            exits=exits,
        )
        print(label, "completed", flush=True)
    tools = {
        tool: run([tool, "--version"], root).stdout.decode().splitlines()[0]
        for tool in ("ld.bfd", "as", "strip", tracer)
    }
    report = dict(
        kernel=platform.release(),
        libc=platform.libc_ver(),
        tools=tools,
        flags=FLAGS,
        linker=LINK,
        cases=CASES,
        builds=builds,
        sha256=record.fingerprint(root),
    )
    (root / "receipt.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="ascii"
    )


def observed(folder: Path, a: str, b: str, status: int) -> tuple[int | None, str]:
    sym, version = contract(a)
    exported, provided = contract(b)
    selected = [
        line.split("\t", 1)[-1]
        for line in (folder / "loader.log").read_text("ascii").splitlines()
        if SONAME in line or "TAG_" in line
    ]
    expected = [
        f"checking for version `{version}' in file ./{SONAME} [0] required by file ./app [0]"
    ]
    if version != provided:
        decision = "version"
        reason = f"version `{version}' not found (required by ./app)"
        expected += [
            f"./{SONAME}: error: version lookup error: {reason} (continued)",
            f"./app: ./{SONAME}: {reason}",
        ]
    elif sym != exported:
        decision = "symbol"
        reason = f"undefined symbol: {sym}, version {version}"
        expected += [
            f"./app: error: symbol lookup error: {reason} (fatal)",
            f"./app: symbol lookup error: ./app: {reason}",
        ]
    else:
        decision = (
            "shrunk" if LAYOUTS[a][0] == 4 and LAYOUTS[b][2] is None else "returned"
        )
        expected += [
            f"binding file ./app [0] to ./{SONAME} [0]: normal symbol `{sym}' [{version}]",
            f"calling init: ./{SONAME}",
        ]
    check(selected == expected, folder)
    match = re.fullmatch(
        rb"(exit|exit_group)\(([0-9]+)\) += \?\n", (folder / "exit.log").read_bytes()
    )
    if not match:
        raise ValueError(folder)
    word = int(match[2])
    check(type(status) is int and word % 256 == status, folder)
    if decision in ("version", "symbol"):
        check(match[1] == b"exit_group" and status != 0, folder)
        return None, decision
    check(match[1] == b"exit", folder)
    return word, decision


def load(root: Path) -> list[Export]:
    """Check the saved byte images and traces without running any archived code."""
    hashes = record.fingerprint(root)
    report = json.loads((root / "receipt.json").read_bytes())
    check(
        report["sha256"] == hashes
        and report["flags"] == FLAGS
        and report["linker"] == LINK,
        root,
    )
    check(report["cases"] == json.loads(json.dumps(CASES)), "cases")
    check(report["builds"].keys() == BUILDS.keys(), "build matrix")
    for key, data in COMMON.items():
        check((root / key).read_bytes() == data, key)
    headers = {}
    for name in LAYOUTS:
        folder = root / "inputs" / name
        raw = {f: (folder / f).read_bytes() for f in sources(name)}
        check(raw == sources(name), folder)
        headers[name] = raw["config.h"]

    def image(digest: str) -> bytes:
        check(re.fullmatch(r"[a-f0-9]{64}", digest) is not None, digest)
        check(hashes["images/" + digest] == digest, digest)
        return (root / "images" / digest).read_bytes()

    all_rows = []
    for label, build in report["builds"].items():
        base = root / label
        check(build["outputs"].keys() == LAYOUTS.keys(), label)
        check(build["exits"].keys() == {f"{a}/{b}" for a, b in RUNS}, label)
        apps, libs = {}, {}
        for name, (off, x, y) in LAYOUTS.items():
            app, lib, direct = build["outputs"][name]
            check(direct == x % 256, name)
            apps[name], libs[name] = image(app), image(lib)
            inspect(name, apps[name], libs[name])
            layout = (base / name / "layout.log").read_bytes()
            check(
                layout == f"{4 if y is None else 8} {off} {x}\n".encode("ascii"), name
            )
        values = {
            (a, b): observed(base / "runs" / a / b, a, b, build["exits"][f"{a}/{b}"])
            for a, b in RUNS
        }
        rows = []
        for key, (a, b, expected, stage) in CASES.items():
            initial, mixed, rebuilt = (values[p] for p in record.combinations(a, b))
            check(
                (initial[1], mixed[1], rebuilt[1]) == ("returned", stage, "returned"),
                key,
            )
            check((initial[0], mixed[0], rebuilt[0]) == expected, key)
            if initial[0] is None or rebuilt[0] is None:
                raise ValueError(key)
            rows.append(
                Export(
                    key,
                    CLIENT,
                    headers[a],
                    headers[b],
                    apps[a],
                    apps[b],
                    libs[a],
                    libs[b],
                    initial[0],
                    mixed[0],
                    rebuilt[0],
                    mixed[1],
                )
            )
        all_rows.append(rows)
    check(
        all(rows == all_rows[0] for rows in all_rows),
        "compiler images or observations differ",
    )
    return all_rows[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.out:
        capture(args.out)
    for row in load(args.out or args.replay):
        print(row.name, row.baseline, row.frozen, row.rebuilt, row.status)


if __name__ == "__main__":
    main()
