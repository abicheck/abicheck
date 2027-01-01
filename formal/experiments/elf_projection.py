# SPDX-License-Identifier: Apache-2.0
"""Build and run five complete SysV AMD64 ELF images in both C17 and C++17.

python -m formal.experiments.elf_projection --out /tmp/elf --lean /tmp/ElfImages.lean

GCC and G++ compile the reader and the data separately. The packer places
their independent, relocation-free sections in a single executable segment.
The mixed release tests binary substitution, without linking incompatible
language declarations. Lean receives the complete files, including headers.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
from pathlib import Path

BASE = 0x400000
SIZE = 160
ENTRY = 120
READER = 144
DATA = 152
OLD = "unsigned tag; unsigned other;"
NEW = "unsigned other; unsigned tag;"
RECORDS = {
    "old": (OLD, (7, 11)),
    "new": (NEW, (11, 7)),
    "control": (OLD, (7, 19)),
    "wide": (OLD, (263, 11)),
}
CASES = {
    # reader, provider, expected process exit
    "old": ("old", "old", 7),
    "mixed": ("old", "new", 11),
    "rebuilt": ("new", "new", 7),
    "control": ("old", "control", 7),
    # The parent sees only the low eight bits of the exit status.
    "wide": ("old", "wide", 7),
}


def image(reader: bytes, data: bytes) -> bytes:
    """ELF64 ET_EXEC, one RX PT_LOAD covering the whole file, no sections."""
    if not 0 < len(reader) <= DATA - READER or len(data) != SIZE - DATA:
        raise ValueError("unexpected reader or record size")
    buf = bytearray(SIZE)
    struct.pack_into(
        "<16sHHIQQQIHHHHHH",
        buf,
        0,
        b"\x7fELF\x02\x01\x01",
        2,
        62,
        1,
        BASE + ENTRY,
        64,
        0,
        0,
        64,
        56,
        1,
        0,
        0,
        0,
    )
    struct.pack_into("<IIQQQQQQ", buf, 64, 1, 5, 0, BASE, BASE, SIZE, SIZE, 4096)
    # Pass the record address in RDI, call the reader, exit with its result.
    stub = (
        b"\x48\x8d\x3d"
        + struct.pack("<i", DATA - (ENTRY + 7))
        + b"\xe8"
        + struct.pack("<i", READER - (ENTRY + 12))
        + bytes.fromhex("89 c7 b8 3c 00 00 00 0f 05")
    )
    buf[ENTRY : ENTRY + len(stub)] = stub
    buf[READER : READER + len(reader)] = reader
    buf[DATA:] = data
    return bytes(buf)


def section(
    path: Path, flags: list[str], fields: str, definition: str, name: str
) -> bytes:
    """The only function or data definition occupies a section of its own."""
    path.write_text(
        f"struct R {{ {fields} }};\n"
        '#ifdef __cplusplus\nextern "C"\n#endif\n' + definition + "\n",
        encoding="ascii",
    )
    obj = path.with_suffix(".o")
    raw = path.with_suffix(".bin")
    subprocess.run([*flags, "-c", path, "-o", obj], check=True)
    subprocess.run(["objcopy", "-O", "binary", "-j", name, obj, raw], check=True)
    return raw.read_bytes()


def collect(directory: Path, compiler: str, std: str) -> dict[str, bytes]:
    directory.mkdir(parents=True, exist_ok=True)
    target = subprocess.check_output([compiler, "-dumpmachine"], text=True).strip()
    if not target.startswith("x86_64-") or "linux" not in target:
        raise ValueError(target)
    flags = [compiler, f"-std={std}", "-O2", "-fcf-protection=none"]
    ext = ".cpp" if std == "c++17" else ".c"
    readers = {
        version: section(
            directory / f"reader-{version}{ext}",
            flags,
            fields,
            "unsigned read_tag(const struct R *p) { return p->tag; }",
            ".text",
        )
        for version, fields in (("old", OLD), ("new", NEW))
    }
    records = {}
    for version, (fields, words) in RECORDS.items():
        data = section(
            directory / f"data-{version}{ext}",
            flags,
            fields,
            f"const struct R data = {{{words[0]}u, {words[1]}u}};",
            ".rodata",
        )
        if data != struct.pack("<II", *words):
            raise ValueError(f"{std} {version}: unexpected data {data.hex()}")
        records[version] = data

    images = {}
    results = {}
    for name, (client, provider, expected) in CASES.items():
        exe = directory / f"{name}.elf"
        exe.write_bytes(image(readers[client], records[provider]))
        exe.chmod(0o755)
        status = subprocess.run([exe], timeout=5, check=False).returncode
        if status != expected:
            raise ValueError(f"{std} {name}: expected exit {expected}, got {status}")
        images[name] = exe.read_bytes()
        results[name] = {
            "reader": client,
            "provider": provider,
            "exit": status,
            "size": len(images[name]),
            "sha256": hashlib.sha256(images[name]).hexdigest(),
        }
    receipt = {
        "compiler": subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        "target": target,
        "flags": flags,
        "images": results,
    }
    (directory / "receipt.json").write_text(
        json.dumps(receipt, indent=2) + "\n", encoding="utf-8"
    )
    return images


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--lean", type=Path, required=True)
    args = parser.parse_args()
    images = collect(args.out / "c17", "gcc", "c17")
    if collect(args.out / "c++17", "g++", "c++17") != images:
        raise ValueError("C and C++ produced different images")
    lines = [
        "-- Generated by formal.experiments.elf_projection.",
        "import Std",
        "",
        "namespace AbiLean.ElfImages",
        "",
    ]
    for name, contents in images.items():
        lines.append(f"def {name} : List UInt8 :=")
        chunks = [", ".join(map(str, contents[i : i + 16])) for i in range(0, SIZE, 16)]
        lines.extend(["  [" + ",\n   ".join(chunks) + "]", ""])
    lines.append("end AbiLean.ElfImages")
    args.lean.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
