# SPDX-License-Identifier: Apache-2.0
"""Run one frozen ELF executable with five replacements of libtag.so.1.

python -m formal.experiments.dso_replacement --out /tmp/dso --lean /tmp/DsoImages.lean

GCC and G++ compile the data and readers separately. This small packer supplies
the ELF headers, dynamic tables and startup code. Linux starts the executable
through its PT_INTERP and glibc resolves the versioned call. The Lean inputs are
all the file bytes, independent of the loader trace or any disassembler.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
from collections import Counter
from pathlib import Path

from formal.experiments.elf_projection import NEW, OLD, section

BASE = 0x400000
PAGE = 4096
INTERP = b"/lib64/ld-linux-x86-64.so.2\0"
SONAME = "libtag.so.1"
ENTRY, PLT, RECORD = 376, 400, 408
RELA, GOT, SLOT = 552, 816, 840
CLIENT_RX, DSO_RX = 576, 384
VERSYM, VERDEF, VERDEFNUM, VERNEED, VERNEEDNUM = (
    0x6FFFFFF0,
    0x6FFFFFFC,
    0x6FFFFFFD,
    0x6FFFFFFE,
    0x6FFFFFFF,
)


def headers(client: bool) -> bytearray:
    """RX covers the first part. RW maps the remainder one page higher."""
    base = BASE if client else 0
    limit = CLIENT_RX if client else DSO_RX
    dynamic_size = 240 if client else 160
    buf = bytearray(limit + dynamic_size + (32 if client else 0))
    rw = base + PAGE + limit
    segments = []
    if client:
        segments.extend([(6, 4, 64, base + 64, 280, 8), (3, 4, 344, base + 344, 28, 1)])
        buf[344:372] = INTERP
    segments.extend(
        [
            (1, 5, 0, base, limit, PAGE),
            (1, 6, limit, rw, len(buf) - limit, PAGE),
            (2, 6, limit, rw, dynamic_size, 8),
        ]
    )
    struct.pack_into(
        "<16sHHIQQQIHHHHHH",
        buf,
        0,
        b"\x7fELF\x02\x01\x01",
        2 if client else 3,
        62,
        1,
        base + ENTRY if client else 0,
        64,
        0,
        0,
        64,
        56,
        len(segments),
        0,
        0,
        0,
    )
    for i, (kind, flags, offset, addr, size, align) in enumerate(segments):
        struct.pack_into(
            "<IIQQQQQQ",
            buf,
            64 + i * 56,
            kind,
            flags,
            offset,
            addr,
            addr,
            size,
            size,
            align,
        )
    return buf


def sysv_hash(name: bytes) -> int:
    value = 0
    for char in name:
        value = (value << 4) + char
        value = (value ^ ((value & 0xF0000000) >> 24)) & 0x0FFFFFFF
    return value


def tables(
    buf: bytearray, symbol: bytes, version: bytes, value: int = 0, size: int = 0
) -> None:
    """One global function, one SysV hash bucket, one named version."""
    client = value == 0
    base = BASE if client else 0
    strings = 416 if client else 248
    symbols, hash_at, versions, info = (strings + n for n in (32, 80, 100, 104))
    names = b"\0" + SONAME.encode() + b"\0" + symbol + b"\0" + version + b"\0"
    buf[strings : strings + len(names)] = names
    # Symbol zero is undefined. Symbol one imports or defines the function.
    struct.pack_into(
        "<IBBHQQ", buf, symbols + 24, 13, 0x12, 0, int(not client), value, size
    )
    struct.pack_into("<5I", buf, hash_at, 1, 2, 1, 0, 0)
    struct.pack_into("<HH", buf, versions, 0, 2 if client else 3)
    tags = [
        (1 if client else 14, 1),  # DT_NEEDED or DT_SONAME
        (4, base + hash_at),
        (5, base + strings),
        (6, base + symbols),
        (10, len(names)),
        (11, 24),
        (VERSYM, base + versions),
    ]
    if client:
        # Verneed and Vernaux. The sole relocation is R_X86_64_JUMP_SLOT.
        struct.pack_into("<HHIII", buf, info, 1, 1, 1, 16, 0)
        struct.pack_into("<IHHII", buf, info + 16, sysv_hash(version), 0, 2, 22, 0)
        struct.pack_into("<QQq", buf, RELA, BASE + PAGE + SLOT, (1 << 32) + 7, 0)
        struct.pack_into("<Q", buf, GOT, BASE + PAGE + CLIENT_RX)
        tags.extend(
            [
                (VERNEED, BASE + info),
                (VERNEEDNUM, 1),
                (3, BASE + PAGE + GOT),
                (23, BASE + RELA),
                (2, 24),
                (20, 7),
                (30, 8),  # RELA, DF_BIND_NOW
            ]
        )
    else:
        # Verdef and Verdaux. Version indices are local to each object.
        struct.pack_into("<HHHHIII", buf, info, 1, 0, 3, 1, sysv_hash(version), 20, 0)
        struct.pack_into("<II", buf, info + 20, 22, 0)
        tags.extend([(VERDEF, info), (VERDEFNUM, 1)])
    start = CLIENT_RX if client else DSO_RX
    for index, (tag, arg) in enumerate([*tags, (0, 0)]):
        struct.pack_into("<QQ", buf, start + 16 * index, tag, arg)


def executable(data: bytes) -> bytes:
    if data != struct.pack("<II", 7, 11):
        raise ValueError("unexpected client record")
    buf = headers(True)
    # Pass the record in RDI, call the PLT and exit with the return value.
    buf[ENTRY : ENTRY + 21] = (
        b"\x48\x8d\x3d"
        + struct.pack("<i", RECORD - (ENTRY + 7))
        + b"\xe8"
        + struct.pack("<i", PLT - (ENTRY + 12))
        + bytes.fromhex("89 c7 b8 3c 00 00 00 0f 05")
    )
    buf[PLT : PLT + 6] = b"\xff\x25" + struct.pack("<i", PAGE + SLOT - (PLT + 6))
    buf[RECORD : RECORD + 8] = data
    tables(buf, b"read_tag", b"TAG_1.0")
    return bytes(buf)


def provider(code: bytes, variant: str) -> bytes:
    if not 0 < len(code) <= 8:
        raise ValueError("unexpected reader size")
    buf = headers(False)
    entry = 240 if variant == "moved" else 232
    buf[entry : entry + len(code)] = code
    tables(
        buf,
        b"miss_tag" if variant == "missing" else b"read_tag",
        b"TAG_2.0" if variant == "wrongVersion" else b"TAG_1.0",
        entry,
        len(code),
    )
    return bytes(buf)


def run_client(client: Path, directory: Path, expected: int | None) -> int:
    """Only the selected directory supplies libtag.so.1 to the interpreter."""
    library = directory / SONAME
    result = subprocess.run(
        [client],
        timeout=5,
        check=False,
        capture_output=True,
        text=True,
        env={
            "LC_ALL": "C",
            "LD_LIBRARY_PATH": str(directory),
            "LD_DEBUG": "versions,bindings",
        },
    )
    trace = result.stderr
    (directory / "loader.log").write_text(trace, encoding="utf-8")
    if directory.name == "wrongVersion":
        evidence = "version `TAG_1.0' not found" in trace
    elif directory.name == "missing":
        evidence = "undefined symbol: read_tag, version TAG_1.0" in trace
    else:
        evidence = any(
            "binding file" in line
            and str(library) in line
            and "read_tag" in line
            and "TAG_1.0" in line
            for line in trace.splitlines()
        )
    # The diagnostic identifies the stage, glibc exit numbers for failures
    # are recorded separately and are not part of the formal judgment.
    status_ok = (
        result.returncode > 0 if expected is None else result.returncode == expected
    )
    if not status_ok or str(library) not in trace or not evidence:
        raise ValueError(f"{directory}: exit {result.returncode}\n{trace}")
    return result.returncode


def collect(root: Path, compiler: str, std: str) -> dict[str, bytes]:
    target = subprocess.check_output([compiler, "-dumpmachine"], text=True).strip()
    if not target.startswith("x86_64-") or "linux" not in target:
        raise ValueError(target)
    root.mkdir(parents=True, exist_ok=True)
    ext = ".cpp" if std == "c++17" else ".c"
    flags = [compiler, f"-std={std}", "-O2", "-fcf-protection=none"]
    data = section(
        root / f"record{ext}", flags, OLD, "const struct R data = {7u, 11u};", ".rodata"
    )
    declaration = "unsigned read_tag(const struct R *p) { return p->tag; }"
    old = section(root / f"old{ext}", flags, OLD, declaration, ".text")
    changed = section(root / f"changed{ext}", flags, NEW, declaration, ".text")
    client = root / "client"
    client.write_bytes(executable(data))
    client.chmod(0o755)
    files = {"client": client.read_bytes()}
    exits = {}
    for variant, expected in (
        ("old", 7),
        ("changed", 11),
        ("moved", 7),
        ("wrongVersion", None),
        ("missing", None),
    ):
        directory = root / variant
        directory.mkdir(exist_ok=True)
        library = directory / SONAME
        library.write_bytes(provider(changed if variant == "changed" else old, variant))
        files[variant] = library.read_bytes()
        exits[variant] = run_client(client, directory, expected)
    if client.read_bytes() != files["client"]:
        raise ValueError("the client changed during the replay")
    report = {
        "compiler": subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        "target": target,
        "flags": flags,
        "exits": exits,
        "files": {
            name: {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            for name, raw in files.items()
        },
    }
    (root / "receipt.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return files


def export(files: dict[str, bytes]) -> str:
    """Share repeated 32-byte blocks without interpreting their contents."""
    parts = {
        name: [raw[i : i + 32] for i in range(0, len(raw), 32)]
        for name, raw in files.items()
    }
    counts = Counter(block for blocks in parts.values() for block in blocks)
    lines = [
        "-- Generated by formal.experiments.dso_replacement.",
        "import Std",
        "",
        "namespace AbiLean.DsoImages",
        "",
    ]
    names = {}
    for i, (block, count) in enumerate(counts.items()):
        if not any(block):
            names[block] = f"List.replicate {len(block)} 0"
        elif count > 1:
            names[block] = f"block{i}"
            lines.append(f"private def block{i} : List UInt8 := {list(block)}")
        else:
            names[block] = str(list(block))
    for name, blocks in parts.items():
        lines.extend(
            [
                "",
                f"def {name} : List UInt8 :=",
                "  " + " ++\n  ".join(names[b] for b in blocks),
            ]
        )
    return "\n".join([*lines, "", "end AbiLean.DsoImages", ""])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--lean", type=Path, required=True)
    args = parser.parse_args()
    root = args.out.resolve()
    files = collect(root / "c17", "gcc", "c17")
    if collect(root / "c++17", "g++", "c++17") != files:
        raise ValueError("C and C++ produced different files")
    args.lean.write_text(export(files), encoding="utf-8")


if __name__ == "__main__":
    main()
