# SPDX-License-Identifier: Apache-2.0
"""Same initial B result, different B results after the same two data writes.

python -B -m formal.experiments.timed_contrast --fixtures /tmp/timed/gcc/c17/inputs --out /tmp/contrast
python -B -m formal.experiments.timed_contrast --replay /tmp/contrast

The first provider also lacks slot. These schedules open only B and make
no claim that the providers are indistinguishable to A. Only the two data
words can differ from each corresponding pinned input. Replay reads bytes
and logs only, without loading libraries or running a compiler or probe.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from . import timed_native as native
from .timed_native import digest, require

PINS = {
    "first": {
        "old": native.SHA256["slot"],
        "new": "25623a1be1e842fab4e6a1cd983d12bf1b0ffdc4ee8fecf7fe07f008d4cc4b6d",
    },
    "second": {
        "old": "1d4aaa63509dd667aa980c1ac87c4a7ea08fdebac77ce017059ead0587f29233",
        "new": native.SHA256["new"],
    },
}
BUILDS = {
    f"{family}/{std}": (cc, std)
    for family, drivers in native.BUILDS.items()
    for std, cc in zip(("c17", "c++17"), drivers, strict=True)
}
CASES = {
    key + suffix: (
        key,
        final,
        ["publish old", *edit, "open b ok", f"read b {value}", "close b"],
    )
    for key, changed in (("first", 6), ("second", 27))
    for suffix, final, edit, value in (
        ("Plain", "old", [], 7),
        ("Write", "new", ["write 6 27"], changed),
    )
}


def providers(files: dict[str, bytes]) -> dict[str, dict[str, bytes]]:
    # slot.so lacks slot, but peer points to word 0. In old.so it points to word 1.
    initial = {
        "first": files["slot"],
        "second": files["old"][:8192] + b"\x07" + files["old"][8193:],
    }
    pairs = {}
    for key, image in initial.items():
        written = image[:8188] + files["new"][8188:8196] + image[8196:]
        pair = {"old": image, "new": written}
        require({k: digest(v) for k, v in pair.items()} == PINS[key], key)
        pairs[key] = pair
    return pairs


def capture(root: Path, source: Path) -> None:
    require(
        platform.system() == "Linux"
        and platform.machine() == "x86_64"
        and os.sysconf("SC_PAGE_SIZE") == 4096,
        "requires Linux x86-64 with 4 KiB pages",
    )
    inputs = native.inputs(source, packed=True)
    pairs = providers(inputs)
    root.mkdir(parents=True, exist_ok=False)
    for folder, images in {"inputs": inputs, **pairs}.items():
        (root / folder).mkdir()
        for name, image in images.items():
            native.checked_copy(root / folder / (name + ".so"), image)
    builds = {}
    for name, (cc, std) in BUILDS.items():
        (root / name).mkdir(parents=True)
        flags = [
            "-std=" + std,
            "-x",
            "c" if std == "c17" else "c++",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
        ]
        with TemporaryDirectory() as tmp:
            exe = Path(tmp) / "probe"
            subprocess.run(
                [cc, *flags, native.PROBE, "-ldl", "-o", exe],
                cwd=tmp,
                check=True,
                timeout=30,
            )
            rows = {
                case: native.run_case(
                    exe,
                    inputs | pairs[key],
                    root / name / case,
                    plan,
                    final_image=final,
                )
                for case, (key, final, plan) in CASES.items()
            }
            builds[name] = dict(
                compiler=subprocess.check_output(
                    [cc, "--version"], text=True
                ).splitlines()[0],
                flags=flags + ["-ldl"],
                probe_sha256=digest(exe.read_bytes()),
                cases=rows,
            )
    report = dict(
        kernel=platform.release(),
        libc=platform.libc_ver(),
        source_sha256=digest(native.PROBE.read_bytes()),
        inputs_sha256=native.SHA256,
        owners_sha256=PINS,
        builds=builds,
        events={k: plan for k, (_, _, plan) in CASES.items()},
    )
    (root / "receipt.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="ascii"
    )


def replay(root: Path) -> None:
    def read(path: Path) -> bytes:
        require(path.is_file() and path.resolve() == path, path)
        return path.read_bytes()

    root = root.resolve()
    saved: dict[str, Any] = json.loads(read(root / "receipt.json"))
    require(
        saved["inputs_sha256"] == native.SHA256 and saved["owners_sha256"] == PINS,
        "pins",
    )
    files = {key: read(root / "inputs" / (key + ".so")) for key in native.SHA256}
    require({k: digest(v) for k, v in files.items()} == native.SHA256, "inputs")
    for folder, images in providers(files).items():
        for name, image in images.items():
            require(read(root / folder / (name + ".so")) == image, (folder, name))
    require(saved["events"] == {k: plan for k, (_, _, plan) in CASES.items()}, "plans")
    require(saved["builds"].keys() == BUILDS.keys(), "builds")
    for name, build in saved["builds"].items():
        require(build["cases"].keys() == CASES.keys(), name)
        for case, (_, _, plan) in CASES.items():
            folder = root / name / case
            events = read(folder / "events.log")
            require(events == ("\n".join(plan) + "\n").encode("ascii"), folder)
            debug = read(folder / "loader.log")
            log = debug.decode("ascii")
            # Older archives used an absolute private directory.
            match = re.search(
                r"in file (\.|/tmp/[^/\s]+)/libshared\.so\.1 \[0\] required by", log
            )
            if match is None:
                raise ValueError(folder)
            row = dict(
                events_sha256=digest(events),
                loader_sha256=digest(debug),
                **native.loader_check(log, match[1], plan),
            )
            require(build["cases"][case] == row, folder)
        print(name, "initial B = 7, 7 and after writes B = 6, 27")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixtures", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.replay and not (args.fixtures or args.out):
        replay(args.replay)
    elif args.fixtures and args.out and not args.replay:
        capture(args.out, args.fixtures)
        replay(args.out)
    else:
        parser.error("use --fixtures DIR --out NEW_DIR or --replay DIR")


if __name__ == "__main__":
    main()
