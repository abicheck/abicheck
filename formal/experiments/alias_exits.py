# SPDX-License-Identifier: Apache-2.0
"""Exercise every exit byte of the two-reader ELF fixture with normal permissions.

python -B -m formal.experiments.alias_exits --out /tmp/exits --compiler gcc

Build fresh local images for C17 and C++17. Only initialized data in the
shared owner changes between runs at a given distance. The original client
reports the exit byte and a separate fixed probe reports both return words.
The output directory is used only for the summary.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from . import alias_reads as alias, data_relocation as data, needed_graph as graph

CASES = tuple(alias.Case(f"distance{d}", (0, d)) for d in range(5))
# alias.owner checks that the writable PT_LOAD has VA minus file offset 4096.
FILE_START = alias.START - 4096


def measure(
    root: Path, directory: Path, target: int, payload: bytes
) -> tuple[int, int]:
    """Compare two independent executions with the expected little-endian slices."""
    env = {"LC_ALL": "C", "LD_LIBRARY_PATH": str(directory)}
    client = subprocess.run(
        [root / "client"], env=env, capture_output=True, timeout=5, check=False
    )
    probe = subprocess.run(
        [root / "probe"], env=env, capture_output=True, timeout=5, check=False
    )
    if (
        client.stdout
        or client.stderr
        or probe.stderr
        or probe.returncode
        or len(probe.stdout) != 8
        or client.returncode != target
        or probe.stdout != payload[:4] + payload[-4:]
    ):
        raise ValueError(
            f"{directory.name}: target {target}, bytes {payload.hex()}, "
            f"client {client.returncode}, probe {probe.returncode} {probe.stdout.hex()}, "
            f"stderr {client.stderr!r} {probe.stderr!r}"
        )
    return struct.unpack("<II", probe.stdout)


def sweep(root: Path, case: alias.Case) -> dict[str, Any]:
    directory = root / case.name
    owner = directory / data.SHARED
    original = alias.owner(owner, case)
    distance = case.offsets[1]
    width = 4 + distance
    transcript = hashlib.sha256()
    example = {}

    def check(s: int, patch: bytes, changed: bool) -> tuple[int, int]:
        with owner.open("r+b") as stream:
            stream.seek(FILE_START)
            stream.write(patch)
        x, y = measure(root, directory, s, patch)
        digest = hashlib.sha256(owner.read_bytes()).digest()
        transcript.update(struct.pack("<BBII", s, changed, x, y) + digest)
        if s == 123:
            example["changed" if changed else "uniform"] = dict(
                exit=s, values=[x, y], bytes=patch.hex(), owner_sha256=digest.hex()
            )
        return x, y

    for s in range(256):
        # 17 * 241 = 1 mod 256. Both words start with this same byte.
        b = 241 * s % 256
        patch = bytes([b]) * width
        x, y = check(s, patch, False)
        if x != y or (16 * x + y) % 256 != s:
            raise ValueError(f"{case.name}: unexpected uniform pair at {s}")
        if distance:
            # Change both contributions in the shared window, including
            # any high bytes of the first word that overlap the second.
            edited = bytearray(patch)
            edited[0] = (b + 1) % 256
            edited[distance] = (b - 16) % 256
            z, v = check(s, bytes(edited), True)
            if x % 16 == z % 16 or y % 256 == v % 256 or (16 * z + v) % 256 != s:
                raise ValueError(f"{case.name}: missing cancellation at {s}")
    return dict(
        distance=distance,
        addends=case.addends,
        file_offset=FILE_START,
        width=width,
        original_owner_sha256=original["sha256"],
        uniform_exits=256,
        cancellations=256 if distance else 0,
        transcript_sha256=transcript.hexdigest(),
        example=example,
    )


def campaign(compiler: str, std: str) -> dict[str, Any]:
    with TemporaryDirectory() as temp:
        root = Path(temp).resolve()
        if any(ch in str(root) for ch in ":;\n$"):
            raise ValueError("use a temporary path without loader separators or tokens")
        alias.build(root, compiler, std, CASES)
        host = {name: graph.identity(root / name) for name in ("client", "probe")}
        first = root / CASES[0].name
        left = data.facts(first / data.LEFT, data.Case(CASES[0].name))
        alias.second_reader(first / data.RIGHT, left)
        for name in (data.LEFT, data.RIGHT):
            host[name] = graph.identity(first / name)
        rows = []
        for case in CASES:
            for name in (data.LEFT, data.RIGHT):
                if graph.identity(root / case.name / name) != host[name]:
                    raise ValueError(f"{case.name}: changed reader {name}")
            rows.append(sweep(root, case))
        for name in ("client", "probe"):
            if graph.identity(root / name) != host[name]:
                raise ValueError(f"changed {name}")
        return dict(host_sha256=host, distances=rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    cpp = "clang++" if args.compiler == "clang" else "g++"
    compilers = {"c17": args.compiler, "c++17": cpp}
    results = {std: campaign(cc, std) for std, cc in compilers.items()}
    if results["c17"] != results["c++17"]:
        raise ValueError("C and C++ images or observations differ")
    report = dict(
        compilers={
            std: subprocess.check_output([cc, "--version"], text=True).splitlines()[0]
            for std, cc in compilers.items()
        },
        linker=subprocess.check_output(
            [graph.LINK[0], "--version"], text=True
        ).splitlines()[0],
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        transcript="Ascending exits 0..255, uniform then changed when distance > 0. Each row is "
        "little-endian <BBII (exit, changed flag, first word, second word) and the 32-byte owner SHA256.",
        **results["c17"],
    )
    args.out.mkdir(parents=True, exist_ok=True)
    data.write_json(args.out / "receipt.json", report)
    print(
        f"{args.compiler}: 1280 uniform + 1024 cancelling pairs per language (C17 and C++17)"
    )


if __name__ == "__main__":
    main()
