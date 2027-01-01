# SPDX-License-Identifier: Apache-2.0
"""Check the two-reader ELF profile's rejection boundary without running fixtures.

python -B -m formal.experiments.alias_controls --out /tmp/controls --compiler gcc

Build fresh files and inspect a supported case first. Each malformed sibling
is a separate, non-executable copy passed only to the Lean file reader.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from elftools.elf.elffile import ELFFile

from . import alias_reads as alias, data_relocation as data, needed_graph as graph
from .alias_reads import LEFT, RIGHT, SHARED

CASE = alias.Case("disjoint", (0, 4))


def edits(directory: Path) -> list[tuple[str, str, int, bytes]]:
    with (directory / SHARED).open("rb") as stream:
        elf = ELFFile(stream)
        relocations = elf.get_section_by_name(".rela.dyn")
        second = relocations["sh_offset"] + relocations["sh_entsize"]
        symbols = elf.get_section_by_name(".dynsym")
        [slot] = symbols.get_symbol_by_name("slot")
        [peer] = [
            i for i, sym in enumerate(symbols.iter_symbols()) if sym.name == "peer"
        ]
        name = symbols["sh_offset"] + peer * symbols["sh_entsize"]
    with (directory / RIGHT).open("rb") as stream:
        text = ELFFile(stream).get_section_by_name(".text")
        if text.data()[10:] != bytes.fromhex("8b00c3"):
            raise ValueError("unexpected read_b final load")
        instruction = text["sh_offset"] + 10
    return [
        ("slot_collision", SHARED, second, alias.SLOT.to_bytes(8, "little")),
        ("peer_past_end", SHARED, second + 16, (16381).to_bytes(8, "little")),
        ("duplicate_export", SHARED, name, slot["st_name"].to_bytes(4, "little")),
        ("unsupported_read_b", RIGHT, instruction, b"\x90"),
    ]


def baseline() -> dict[str, Any]:
    events = {"open": dict(status="returned", values=[7, 11], exit=123)}
    for mode, reason in (("protect", "protected"), ("unmap", "unmapped")):
        events[mode + "Slot"] = dict(
            status="fault", reader="a", pc=7, offset=8192, index=0, reason=reason
        )
        events[mode + "Data"] = dict(
            status="fault",
            reader="b",
            first=7,
            pc=10,
            offset=12288,
            index=0,
            reason=reason,
        )
    return events


def campaign(root: Path, compiler: str, standard: str) -> dict[str, Any]:
    alias.build(root, compiler, standard, (CASE,))
    directory = root / CASE.name
    owner = alias.owner(directory / SHARED, CASE)
    if owner["values"] != [7, 11]:
        raise ValueError("unexpected baseline words")
    files = {
        "client": root / "client",
        **{n: directory / n for n in (LEFT, RIGHT, SHARED)},
    }
    for path in files.values():
        path.chmod(0o600)
    digests = {k: graph.identity(path) for k, path in files.items()}
    clean = alias.inspect(root, directory)
    if clean.returncode or clean.stderr or json.loads(clean.stdout) != baseline():
        raise ValueError(f"unexpected baseline result: {clean}")

    controls = []
    for test, name, offset, value in edits(directory):
        copy = root / test
        copy.mkdir()
        for library in (LEFT, RIGHT, SHARED):
            path = copy / library
            path.write_bytes(files[library].read_bytes())
            path.chmod(0o600)
        target = copy / name
        before = target.read_bytes()
        target.write_bytes(before[:offset] + value + before[offset + len(value) :])
        after = target.read_bytes()
        changed = [
            i for i, (a, b) in enumerate(zip(before, after, strict=True)) if a != b
        ]
        if not changed or after[offset : offset + len(value)] != value:
            raise ValueError(f"{test}: missing edit")
        result = alias.inspect(root, copy)
        if (
            result.returncode != 1
            or result.stdout
            or not result.stderr.startswith("unsupported")
        ):
            raise ValueError(
                f"{test}: expected unsupported with no report, got {result}"
            )
        controls.append(
            dict(
                test=test,
                file=name,
                offset=offset,
                changed_offsets=changed,
                before=before[offset : offset + len(value)].hex(),
                after=value.hex(),
                before_sha256=digests[name],
                after_sha256=graph.identity(target),
                returncode=result.returncode,
                stdout=result.stdout,
                stderr=result.stderr.strip(),
            )
        )
    if any(graph.identity(p) != digests[k] for k, p in files.items()):
        raise ValueError("clean inputs changed")
    return dict(sha256=digests, normal=json.loads(clean.stdout), controls=controls)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    cpp = "clang++" if args.compiler == "clang" else "g++"
    tools, results = {}, {}
    for standard, compiler in (("c17", args.compiler), ("c++17", cpp)):
        tools[compiler] = subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0]
        with TemporaryDirectory() as temp:
            results[standard] = campaign(Path(temp).resolve(), compiler, standard)
    if results["c17"] != results["c++17"]:
        raise ValueError("C and C++ images or reports differ")
    args.out.mkdir(parents=True, exist_ok=True)
    data.write_json(args.out / "receipt.json", dict(tools=tools, results=results))
    print(
        f"{args.compiler}: accepted disjoint and rejected four siblings in C17 and C++17"
    )


if __name__ == "__main__":
    main()
