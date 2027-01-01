# SPDX-License-Identifier: Apache-2.0
"""Sweep both four-byte loads over one eight-byte record on Linux x86-64.

python -m formal.experiments.needed_windows --out /tmp/windows --check-lean

Use --compiler clang for clang/clang++ in place of gcc/g++. Both use ld.bfd.
Keep separate output directories. As in needed_graph, the client and
probe can differ across assemblers in unallocated section metadata.

The frozen client exposes only an exit byte. A separate fixed probe with
the same calls and data writes the two full return registers to stdout.
Check both sets of glibc bindings, then compare Lean on the original
client with the exit, register pair, load order and selected definitions.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import struct
import subprocess
from dataclasses import replace
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

from elftools.elf.elffile import ELFFile

from . import needed_graph as graph

OFFSETS = range(5)
WINNERS = {"read_a": graph.SONAME["right"], "read_b": graph.SONAME["leaf"]}
ORDER = [graph.SONAME[node] for node in graph.NODES]
WRITE_PAIR = """
    sub $8, %rsp
    mov %r12d, (%rsp)
    mov %eax, 4(%rsp)
    mov $1, %eax
    mov $1, %edi
    mov %rsp, %rsi
    mov $8, %edx
    syscall
    xor %edi, %edi
"""


def build(root: Path, compiler: str, std: str) -> dict[str, dict[str, object]]:
    """Prepare the same client and diamond as needed_graph with ten readers."""
    root.mkdir(parents=True, exist_ok=True)
    files = {}
    cpp_flags = ["-fno-exceptions", "-fno-rtti"] if std == "c++17" else []
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copy2(graph.build(work, compiler, std), root / "client")
        seeds = work / "link"
        before, rest = graph.START.split("    shl $4, %r12d")
        _, after = rest.split("    mov %eax, %edi")
        source = root / "probe.s"
        source.write_text(before + WRITE_PAIR + after, encoding="ascii")
        obj = work / "probe.o"
        subprocess.run([compiler, "-c", source, "-o", obj], check=True)
        subprocess.run(
            [
                *graph.LINK,
                "-no-pie",
                "--dynamic-linker",
                "/lib64/ld-linux-x86-64.so.2",
                "-o",
                root / "probe",
                obj,
                seeds / graph.SONAME["left"],
                seeds / graph.SONAME["right"],
            ],
            check=True,
        )
        for node, spec in graph.DIAMOND.items():
            name = graph.SONAME[node]
            if name not in WINNERS.values():
                shutil.copy2(work / "diamond" / name, root / name)
                files[name] = graph.check_elf(root / name, spec)
                continue
            for offset in OFFSETS:
                directory = root / f"offset{offset}"
                directory.mkdir(exist_ok=True)
                obj = work / f"{spec.function}{offset}.o"
                if offset in (1, 2, 3):
                    src = (
                        root
                        / f"{spec.function}{offset}.{'c' if std == 'c17' else 'cpp'}"
                    )
                    src.write_text(
                        graph.READER.replace("FUNCTION", spec.function).replace(
                            "OFFSET", str(offset)
                        ),
                        encoding="ascii",
                    )
                    subprocess.run(
                        [
                            compiler,
                            f"-std={std}",
                            "-O2",
                            "-fPIC",
                            "-fno-ident",
                            "-fno-unwind-tables",
                            "-fno-asynchronous-unwind-tables",
                            "-fcf-protection=none",
                            *cpp_flags,
                            "-c",
                            src,
                            "-o",
                            obj,
                        ],
                        check=True,
                    )
                path = directory / name
                subprocess.run(
                    [
                        *graph.LINK,
                        "-shared",
                        "-soname",
                        name,
                        "--version-script",
                        work / spec.version,
                        "-o",
                        path,
                        obj,
                        *(seeds / graph.SONAME[child] for child in spec.needs),
                    ],
                    check=True,
                )
                files[f"offset{offset}/{name}"] = reader_info(path, spec, offset, work)
    return files


def reader_info(
    path: Path, spec: graph.Dso, offset: int, work: Path
) -> dict[str, object]:
    if offset in (0, 4):
        return graph.check_elf(path, replace(spec, offset=offset))
    # The shared checker covers 0 and 4. For the other displacements verify
    # that the entire linked image differs from the checked 4 only in disp8.
    ref = work / "changed" / path.name
    info = graph.check_elf(ref, replace(spec, offset=4))
    raw = ref.read_bytes()
    old = bytes.fromhex("8b4704c3")
    new = bytes([0x8B, 0x47, offset, 0xC3])
    if raw.count(old) != 1 or path.read_bytes() != raw.replace(old, new):
        raise ValueError(f"{path}: unexpected change outside the displacement")
    return dict(info, sha256=graph.identity(path), code=new.hex())


def execute(exe: Path, directory: Path) -> subprocess.CompletedProcess[bytes]:
    run = subprocess.run(
        [exe],
        env={
            "LC_ALL": "C",
            "LD_LIBRARY_PATH": str(directory),
            "LD_DEBUG": "files,bindings,versions",
        },
        capture_output=True,
        timeout=5,
        check=False,
    )
    log = directory / f"{exe.name}.log"
    log.write_bytes(run.stderr)
    lines = [re.sub(r"^\s*\d+:\s*", "", s) for s in run.stderr.decode().splitlines()]
    maps = [
        m[1]
        for line in lines
        if (m := re.fullmatch(r"file=(.+) \[0\];\s+generating link map", line))
    ]
    bindings = [
        line for line in lines if line.startswith(f"binding file {exe} [0] to ")
    ]
    if maps != ORDER or bindings != [
        f"binding file {exe} [0] to {directory / filename} [0]: normal symbol `{name}' [TAG_1.0]"
        for name, filename in WINNERS.items()
    ]:
        raise ValueError(f"{log}: unexpected link maps or bindings")
    return run


def inspect(client: Path, directory: Path, expected: dict[str, object]) -> None:
    entries = sorted(directory.glob("*.so.1"), reverse=True)
    run = subprocess.run(
        [
            "lake",
            "env",
            "lean",
            "--run",
            "NeededInspect.lean",
            "--",
            "--values",
            client,
            *entries,
        ],
        cwd=Path(__file__).resolve().parents[1] / "lean",
        text=True,
        stdout=subprocess.PIPE,
        check=True,
        timeout=90,
    )
    log = directory / "lean.json"
    log.write_text(run.stdout, encoding="utf-8")
    if json.loads(run.stdout) != expected:
        raise ValueError(f"{log}: expected {expected}, got {run.stdout}")


def campaign(
    root: Path, compiler: str, std: str, check_lean: bool
) -> dict[str, object]:
    files = build(root, compiler, std)
    client, probe = root / "client", root / "probe"
    record = struct.pack("<II", 7, 11)
    for exe in (client, probe):
        files[exe.name] = graph.check_elf(exe, None)
        with exe.open("rb") as stream:
            if ELFFile(stream).get_section_by_name(".rodata").data() != record:
                raise ValueError(f"{exe}: unexpected record")
    rows = []
    pairs = set()
    exits: dict[int, list[str]] = {}
    for a, b in product(OFFSETS, repeat=2):
        directory = root / f"a{a}-b{b}"
        directory.mkdir(exist_ok=True)
        selected = {}
        for node in graph.NODES:
            name = graph.SONAME[node]
            offset = {"right": a, "leaf": b}.get(node)
            key = name if offset is None else f"offset{offset}/{name}"
            selected[name] = files[key]
            shutil.copy2(root / key, directory / name)
        native = execute(client, directory)
        observed = execute(probe, directory)
        expected = tuple(struct.unpack_from("<I", record, i)[0] for i in (a, b))
        if observed.returncode != 0 or observed.stdout != struct.pack("<II", *expected):
            raise ValueError(f"{directory}: expected register pair {expected}")
        values = struct.unpack("<II", observed.stdout)
        if native.returncode != ((values[0] << 4) + values[1]) & 255 or native.stdout:
            raise ValueError(f"{directory}: unexpected exit {native.returncode}")
        row = graph.expected_lean(client, selected, ORDER, WINNERS, native.returncode)
        row["values"] = list(values)
        if check_lean:
            inspect(client, directory, row)
        for path in [client, probe, *directory.glob("*.so.1")]:
            info = files[path.name] if path.parent == root else selected[path.name]
            if graph.identity(path) != info["sha256"]:
                raise ValueError(f"{path} changed during replay")
        rows.append({"case": directory.name, "offsets": [a, b], **row})
        pairs.add(values)
        exits.setdefault(native.returncode, []).append(directory.name)
    if len(pairs) != 25 or len(exits) != 9:
        raise ValueError(f"{len(pairs)} pairs, {len(exits)} exit codes")
    result = {
        "files": files,
        "bindings": WINNERS,
        "pairs": len(pairs),
        "exit_groups": exits,
        "cases": rows,
        "checked_lean": check_lean,
    }
    report = {
        "standard": std,
        "compiler": subprocess.check_output(
            [compiler, "--version"], text=True
        ).splitlines()[0],
        "linker": subprocess.check_output(
            [graph.LINK[0], "--version"], text=True
        ).splitlines()[0],
        "glibc": os.confstr("CS_GNU_LIBC_VERSION"),
        **result,
    }
    (root / "receipt.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    root, cc, cxx, check_lean = graph.parse_options(__doc__)
    c = campaign(root / "c17", cc, "c17", check_lean)
    cpp = campaign(root / "c++17", cxx, "c++17", check_lean)
    if c != cpp:
        raise ValueError("C and C++ images or observations differ")
    print(
        "25 distinct return pairs, 9 exit codes per language (C17 and C++17)"
        + (", all matched Lean" if check_lean else "")
    )


if __name__ == "__main__":
    main()
