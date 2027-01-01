# SPDX-License-Identifier: Apache-2.0
"""Change only a packed ELF import/export contract around the fixed first record.

python -B -m formal.experiments.record_denials --out /tmp/record-denials
python -B -m formal.experiments.record_denials --replay /tmp/record-denials

The read_tag machine code and object data are identical to record_native's
first fixture. miss_tag simulates a different external name in the packer.
No C or C++ declaration was renamed. Replay never executes archived files.
"""

from __future__ import annotations

import argparse
import json
import platform
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from . import dso_replacement as dso, record_native as native
from .header_native import check, sha

LEAF = bytes.fromhex("8b 07 c3")
BASE = native.images("first", struct.pack("<ii", 7, 11), LEAF)
CONTRACTS = {
    "version": ("read_tag", "TAG_2.0"),
    "symbol": ("miss_tag", "TAG_1.0"),
}


def fixtures() -> dict[str, tuple[bytes, bytes]]:
    result = {}
    for key, (name, version) in CONTRACTS.items():
        app, lib = map(bytearray, BASE)
        dso.tables(app, name.encode(), version.encode())
        dso.tables(lib, name.encode(), version.encode(), 232, len(LEAF))
        check(app[:416] == BASE[0][:416] and lib[:248] == BASE[1][:248], key)
        result[key] = bytes(app), bytes(lib)
    return result


def archive_inputs() -> dict[str, bytes]:
    inputs = {"first.h": native.SOURCES["first.h"], "client.txt": native.CLIENT}
    for key, (app, lib) in {"base": BASE, **fixtures()}.items():
        inputs[f"{key}/app"] = app
        inputs[f"{key}/{dso.SONAME}"] = lib
    return inputs


def measure(app: bytes, lib: bytes, log: Path) -> int:
    with TemporaryDirectory(dir="/tmp") as tmp:
        cwd = Path(tmp)
        for name, raw in (("app", app), (dso.SONAME, lib)):
            (cwd / name).write_bytes(raw)
            (cwd / name).chmod(0o500)
        result = subprocess.run(
            ["./app"],
            cwd=cwd,
            timeout=5,
            capture_output=True,
            env={
                "LC_ALL": "C",
                "LD_LIBRARY_PATH": ".",
                "LD_DEBUG": "versions,bindings",
            },
        )
        check(not result.stdout and (cwd / "app").read_bytes() == app, log)
        check((cwd / dso.SONAME).read_bytes() == lib, log)
        log.write_bytes(result.stderr)
        return result.returncode


def capture(root: Path) -> None:
    check(
        platform.system() == "Linux" and platform.machine() == "x86_64",
        "requires Linux x86-64",
    )
    root.mkdir(parents=True)
    for key, raw in archive_inputs().items():
        path = root / key
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(raw)
    exits = {"baseline": measure(*BASE, root / "base" / "baseline.log")}
    for key, (app, lib) in fixtures().items():
        exits[key] = {
            "rebuilt": measure(app, lib, root / key / "rebuilt.log"),
            "frozen": measure(BASE[0], lib, root / key / "frozen.log"),
        }
    report = dict(
        libc=platform.libc_ver(), exits=exits, sha256=native.fingerprint(root)
    )
    (root / "receipt.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="ascii"
    )


def verify(log: Path, status: int, name: str, version: str, denial: str = "") -> None:
    lines = [
        s.split("\t", 1)[-1]
        for s in log.read_text("ascii").splitlines()
        if "TAG_" in s or dso.SONAME in s or "_tag" in s
    ]
    request = f"checking for version `{version}' in file ./libtag.so.1 [0] required by file ./app [0]"
    if not denial:
        check(
            status == 7
            and lines
            == [
                request,
                f"binding file ./app [0] to ./libtag.so.1 [0]: normal symbol `{name}' [{version}]",
                "calling init: ./libtag.so.1",
            ],
            log,
        )
        return
    # The diagnostic identifies the failure. Status numbers are glibc observations.
    if denial == "version":
        reason = "version `TAG_1.0' not found (required by ./app)"
        expected = [
            f"./libtag.so.1: error: version lookup error: {reason} (continued)",
            f"./app: ./libtag.so.1: {reason}",
        ]
    else:
        reason = "undefined symbol: read_tag, version TAG_1.0"
        expected = [
            f"./app: error: symbol lookup error: {reason} (fatal)",
            f"./app: symbol lookup error: ./app: {reason}",
        ]
    check(0 < status < 256 and status != 7 and lines == [request, *expected], log)


def load(path: Path) -> dict[str, tuple[bytes, bytes]]:
    hashes = native.fingerprint(path)
    report = json.loads((path / "receipt.json").read_bytes())
    check(report["sha256"] == hashes, "hashes")
    for key, raw in archive_inputs().items():
        check((path / key).read_bytes() == raw and hashes[key] == sha(raw), key)
    exits = report["exits"]
    verify(path / "base" / "baseline.log", exits["baseline"], "read_tag", "TAG_1.0")
    images = {}
    for key, (name, version) in CONTRACTS.items():
        base = path / key
        verify(base / "rebuilt.log", exits[key]["rebuilt"], name, version)
        verify(base / "frozen.log", exits[key]["frozen"], "read_tag", "TAG_1.0", key)
        images[key] = (base / "app").read_bytes(), (base / dso.SONAME).read_bytes()
    return images


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.out:
        capture(args.out)
    print(
        "Verified baseline, rebuilt and frozen cases for",
        ", ".join(load(args.out or args.replay)),
    )


if __name__ == "__main__":
    main()
