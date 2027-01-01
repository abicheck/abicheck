# SPDX-License-Identifier: Apache-2.0
"""Check glibc's post-binding bytes on the successful owner and boundary cases.

python -B -m formal.experiments.phase_snapshot --out /tmp/snap-gcc --compiler gcc

Linux x86-64, GNU ld.bfd, eager binding. Run only fresh private fixtures.
For each case first run the frozen executable and two-word probe normally.
Then add the observer last in LD_PRELOAD and run the same executable again.
Its constructor reports the file-backed contents of the test PT_LOADs before
the executable entry point. This checks final bytes, not the order of stores.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from elftools.elf.elffile import ELFFile

from . import owner_reads as owners
from .live_compare import BOUNDARY, exported, inputs
from .live_tables import boundary, inspect, require
from .owner_reads import LEFT, RIGHT, Scenario

Report = dict[str, Any]
ROLES = ("client", "left", "right", "owner", "extra")
ADJUSTED = {
    4: "DT_HASH",
    5: "DT_STRTAB",
    6: "DT_SYMTAB",
    7: "DT_RELA",
    0x6FFFFFF0: "DT_VERSYM",
}
DEBUG = 21
FLAGS = [
    "-std=c17",
    "-O2",
    "-Wall",
    "-Wextra",
    "-Werror",
    "-fPIC",
    "-shared",
    "-fvisibility=hidden",
    "-fuse-ld=bfd",
    "-Wl,-z,now",
    "-ldl",
]


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


@dataclass
class Capture:
    base: int
    segments: dict[int, bytes]

    def load(self, va: int, size: int = 8) -> int:
        (word,) = [
            data[va - start : va - start + size]
            for start, data in self.segments.items()
            if start <= va and va + size <= start + len(data)
        ]
        return int.from_bytes(word, "little")


def decode(raw: bytes) -> tuple[int, dict[str, Capture]]:
    (debug,) = struct.unpack_from("<Q", raw)
    require(debug != 0, "null _r_debug")
    pos = 8
    images: dict[str, Capture] = {}
    while pos < len(raw):
        index, base, va, size = struct.unpack_from("<4Q", raw, pos)
        pos += 32
        role = ROLES[index]
        image = images.setdefault(role, Capture(base, {}))
        require(base == image.base and va not in image.segments, role)
        require((base == 0) == (role == "client") and base % 4096 == 0, role)
        require(0 < size <= len(raw) - pos, (role, va, size))
        image.segments[va] = raw[pos : pos + size]
        pos += size
    return debug, images


def check_image(
    root: Path, path: Path, image: Capture, debug: int, targets: dict[str, int]
) -> Report:
    """Account for every file-backed byte, including unchanged padding."""
    raw = path.read_bytes()
    meta = inspect(raw)
    with path.open("rb") as stream:
        loads = list(ELFFile(stream).iter_segments(type="PT_LOAD"))
        original = {p["p_vaddr"]: p.data() for p in loads if p["p_filesz"]}
    require(original.keys() == image.segments.keys(), path)
    expected = {va: bytearray(data) for va, data in original.items()}

    def word(va: int, value: int) -> list[int]:
        (start,) = [
            p for p, data in original.items() if p <= va and va + 8 <= p + len(data)
        ]
        (old,) = struct.unpack_from("<Q", original[start], va - start)
        actual = image.load(va)
        require(actual == value, (path, va, old, actual, value))
        struct.pack_into("<Q", expected[start], va - start, value)
        return [va, old, actual]

    dynamic = []
    adjusted = set()
    va, limit = meta["tables"]["PT_DYNAMIC"]
    (start,) = [p for p, data in original.items() if p <= va and limit <= p + len(data)]
    for offset in range(0, meta["first_null_end"] - va, 16):
        key, old = struct.unpack_from("<QQ", original[start], va - start + offset)
        value = old
        if key == DEBUG:
            require(not image.base and old == 0, path)
            value = debug
        elif image.base and key in ADJUSTED:
            require(old != 0, (path, key))
            value += image.base
        if old != value:
            adjusted.add(key)
        dynamic.append([key, *word(va + offset + 8, value)])
    require(adjusted == (ADJUSTED.keys() if image.base else {DEBUG}), (path, adjusted))

    writes = []
    for r in meta["writes"]:
        if r["type"] == "RELATIVE":
            value = image.base + r["addend"]
        else:
            require(r["addend"] == 0, r)
            value = targets[r["symbol"]]
        writes.append(word(r["target"][0], value))
    require(expected == image.segments, f"{path}: other bytes changed in PT_LOAD")
    changes = [
        [start + i, old, new]
        for start, data in original.items()
        for i, (old, new) in enumerate(zip(data, image.segments[start], strict=True))
        if old != new
    ]
    return dict(
        path=str(path.relative_to(root)),
        sha256=digest(raw),
        base=image.base,
        segments=[[p, len(b)] for p, b in original.items()],
        dynamic=dynamic,
        writes=writes,
        changes=changes,
    )


def sample(root: Path, case: Scenario, files: Report) -> Report:
    native = owners.execute(root, case, "client")
    probe = owners.execute(root, case, "probe")
    directory = root / case.name
    trace = owners.trace(directory / "client.log", case, files)
    require(trace == owners.trace(directory / "probe.log", case, files), case.name)
    require(probe == 0 and trace["failure"] is None, trace)
    values = list(struct.unpack("<II", (directory / "probe.bin").read_bytes()))
    require(native == (16 * values[0] + values[1]) % 256, (case.name, native, values))

    env = owners.environment(root, case)
    preload = [env["LD_PRELOAD"]] if case.before else []
    env["LD_PRELOAD"] = os.pathsep.join([*preload, str(root / "snapshot.so")])
    run = subprocess.run(
        [root / "client"], env=env, timeout=5, capture_output=True, check=False
    )
    require(
        run.returncode == native and not run.stderr,
        (case.name, run.returncode, run.stderr),
    )
    debug, images = decode(run.stdout)
    (directory / "snapshot.bin").write_bytes(run.stdout)

    paths = inputs(root, case)
    require(case.selected is not None, case.name)
    roles = {"client": "client", LEFT: "left", RIGHT: "right", case.selected: "owner"}
    if case.before:
        roles["before"] = "extra"
    require(set(images) == set(roles.values()), case.name)
    # Predict each eager symbol slot from the binding winner of the ordinary
    # run, the actual export value and this run's address randomization.
    targets: dict[str, dict[str, int]] = {name: {} for name in roles}
    for requester, symbol, winner in trace["bindings"]:
        targets[requester][symbol] = images[roles[winner]].base + exported(
            paths[winner], symbol
        )
    objects = {
        role: check_image(root, paths[name], images[role], debug, targets[name])
        for name, role in roles.items()
    }

    # Follow the measured GLOB_DAT value, then the measured pointer, and
    # compare these final four bytes to the separate probe for each reader.
    routes, offsets = [], []
    for i, reader in enumerate(("left", "right")):
        ((_, _, address),) = objects[reader]["writes"]
        (owner,) = [
            role
            for role in ("owner", "extra")
            if role in images and address == images[role].base + owners.SLOT + 8 * i
        ]
        data = images[owner]
        offset = data.load(address - data.base) - data.base
        require(data.load(offset, 4) == values[i], (case.name, reader, offset))
        routes.append(owner == "extra")
        offsets.append(offset)
    return dict(
        case=case.name,
        exit=native,
        values=values,
        debug=debug,
        route=routes + offsets,
        objects=objects,
        bindings=trace["bindings"],
        snapshot_sha256=digest(run.stdout),
    )


def campaign(root: Path, family: str, std: str) -> Report:
    cc = family if std == "c17" else {"gcc": "g++", "clang": "clang++"}[family]
    require(not any(c in str(root) for c in ":; \t\n$"), "unexpected temporary path")
    owners.build(root, cc, std)
    source = Path(__file__).with_suffix(".c")
    subprocess.run([family, source, *FLAGS, "-o", root / "snapshot.so"], check=True)
    fixed = owners.host(root)
    boundary(root / BOUNDARY.name / "early")
    (root / BOUNDARY.name / "late").mkdir()
    cases = []
    skipped = {}
    for case in (*owners.CASES, BOUNDARY):
        files = owners.inputs(root, case)
        failure, _ = owners.expected_link(case, files)
        if failure:
            skipped[case.name] = failure
            continue
        cases.append(sample(root, case, files))
        require(files == owners.inputs(root, case), case.name)
    require(owners.host(root) == fixed, "host files changed")
    require(len(cases) == 15 and len(skipped) == 10, skipped)
    result = dict(
        compiler=subprocess.check_output([cc, "--version"], text=True).splitlines()[0],
        standard=std,
        glibc=os.confstr("CS_GNU_LIBC_VERSION"),
        linker=subprocess.check_output(["ld.bfd", "--version"], text=True).splitlines()[
            0
        ],
        observer=dict(
            compiler=family,
            flags=FLAGS,
            source_sha256=digest(source.read_bytes()),
            sha256=digest((root / "snapshot.so").read_bytes()),
        ),
        columns=dict(
            dynamic=["tag", "value_va", "old", "new"],
            writes=["va", "old", "new"],
            changes=["va", "old_byte", "new_byte"],
            segments=["va", "filesz"],
        ),
        adjusted=ADJUSTED,
        cases=cases,
        skipped_before_entry=skipped,
    )
    (root / "receipt.json").write_text(
        json.dumps(result, separators=(",", ":")) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compiler", choices=("gcc", "clang"), default="gcc")
    args = parser.parse_args()
    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        parser.error("use a new or empty output directory")
    for std in ("c17", "c++17"):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            report = campaign(root, args.compiler, std)
            shutil.copytree(root, args.out / std)
            print(
                f"{args.compiler} {std}: {len(report['cases'])} post-binding snapshots verified"
            )


if __name__ == "__main__":
    main()
