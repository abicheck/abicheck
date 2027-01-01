# SPDX-License-Identifier: Apache-2.0
"""Replay all 16 exit residues and high unsigned words on Linux x86-64.

python -B -m formal.experiments.data_residues --out /tmp/residues --compiler gcc

Only freshly built images run. Replace the first four bytes of the owner's
.data in the original image for each sample. The ordinary client supplies
the exit status and a separate fixed probe reports both full return words.
"""

from __future__ import annotations

import argparse
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from elftools.elf.elffile import ELFFile

from . import data_relocation as data, needed_graph as graph

WORDS = (*range(16), 0x80000000, 0xFFFFFFFF, 0x12345678, 0xFEDCBA07)


def campaign(root: Path, compiler: str, std: str) -> dict[str, Any]:
    if any(ch in str(root) for ch in ":;\n$"):
        raise ValueError("use a temporary path without loader separators or tokens")
    data.build(root, compiler, std)
    baseline = data.Case("baseline")
    directory = root / baseline.name
    client, probe = root / "client", root / "probe"
    files = data.inventory(root, baseline)
    files["probe"] = data.facts(probe, baseline)
    owner = directory / data.SHARED
    original = owner.read_bytes()
    with owner.open("rb") as stream:
        cut = ELFFile(stream).get_section_by_name(".data")["sh_offset"]
    if cut != 4096 or original[cut : cut + 4] != (7).to_bytes(4, "little"):
        raise ValueError("unexpected baseline word or file offset")

    rows = []
    for x in WORDS:
        case = data.Case("baseline", (x, 11))
        owner.write_bytes(
            original[:cut] + x.to_bytes(4, "little") + original[cut + 4 :]
        )
        variant = data.facts(owner, case)
        row = data.observation(
            root, case, data.run(client, directory), data.run(probe, directory)
        )
        if {**row["files"], "probe": row["probe"]} != {**files, data.SHARED: variant}:
            raise ValueError(f"{x}: image changed during replay")
        values = row["expected"]["values"]
        status = row["native_exit"]
        if values != [x, 11] or status != 16 * (x % 16) + 11:
            raise ValueError(f"{x}: observed {values} and exit {status}")
        rows.append(dict(word=x, sha256=variant["sha256"], values=values, exit=status))
    exits = sorted({r["exit"] for r in rows})
    if exits != list(range(11, 256, 16)):
        raise ValueError(f"unexpected exit residues {exits}")
    return dict(
        baseline={k: v["sha256"] for k, v in files.items()},
        offset=cut,
        exits=exits,
        cases=rows,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    cpp = "clang++" if args.compiler == "clang" else "g++"
    results = {}
    for std, compiler in (("c17", args.compiler), ("c++17", cpp)):
        with TemporaryDirectory() as tmp:
            results[std] = campaign(Path(tmp).resolve(), compiler, std)
    if results["c17"] != results["c++17"]:
        raise ValueError("C and C++ images or observations differ")
    tools = {}
    for tool in (args.compiler, cpp, graph.LINK[0]):
        version = subprocess.check_output([tool, "--version"], text=True)
        tools[tool] = version.splitlines()[0]
    report = dict(
        tools=tools,
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        results=results,
    )
    args.out.mkdir(parents=True, exist_ok=True)
    data.write_json(args.out / "receipt.json", report)
    print(f"{len(WORDS)} word pairs, 16 exit codes per language (C17 and C++17)")


if __name__ == "__main__":
    main()
