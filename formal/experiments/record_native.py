# SPDX-License-Identifier: Apache-2.0
"""Compare a direct source read, a frozen SysV client, and a rebuilt one.

python -B -m formal.experiments.record_native --out /tmp/records
python -B -m formal.experiments.record_native --replay /tmp/records

Only fixed sources and freshly assembled images are run. The packer keeps
the caller's object bytes and the provider's leaf in separate ELF files.
Mixed layouts are a binary substitution test. No translation unit combines
incompatible declarations. strace records the argument of the test program's
exit syscall before Linux reduces it to the status seen by the parent.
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
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

from . import dso_replacement as dso
from .header_native import BUILDS, check, run, sha, tokens


class Record(NamedTuple):
    name: str
    client: bytes
    old: bytes
    new: bytes
    oldApp: bytes
    newApp: bytes
    oldLib: bytes
    newLib: bytes
    baseline: int
    frozen: int
    rebuilt: int


WIDE = 0x7EDCBA07
# Offset of inner.x, value of inner.x, value of y.
LAYOUTS = {
    "first": (0, 7, 11),
    "second": (4, 7, 11),
    "same": (0, 11, 11),
    "sameSecond": (4, 11, 11),
    "high": (0, WIDE, 7),
    "highSecond": (4, WIDE, 7),
}
# Expected full values specified independently of the image/trace checks.
CASES = {
    "matched": ("first", "first", (7, 7, 7)),
    "reorder": ("first", "second", (7, 11, 7)),
    "changed": ("first", "same", (7, 7, 11)),
    "both": ("first", "highSecond", (7, 11, WIDE)),
    "masked": ("same", "sameSecond", (11, 11, 11)),
    "reversedFields": ("second", "first", (7, 11, 7)),
    "wide": ("high", "first", (WIDE, WIDE, 7)),
    "wideFrozen": ("highSecond", "high", (WIDE, 7, WIDE)),
}
INCLUDE = b'#include "config.h"\n'
CLIENT = INCLUDE + b"int main ( void ) { LOCAL return pair . inner . x ; } \n"
LINKAGE = INCLUDE + b'#ifdef __cplusplus\nextern "C"\n#endif\n'
# Taking the address forces emission of the header's exact static object.
DATA = LINKAGE + b"const struct Pair *data(void) { return &pair; }\n"
READER = LINKAGE + b"int read_tag(const struct Pair *p) { return p->inner.x; }\n"
LAYOUT = (
    INCLUDE
    + b"""#include <stddef.h>
#include <stdio.h>
int main(void) {
    printf("%zu %zu %zu %zu %d\\n", sizeof pair, sizeof pair.inner,
           offsetof(struct Pair, inner) + offsetof(struct Inner, x),
           offsetof(struct Pair, y), pair.inner.x);
    return 0;
}
"""
)
FLAGS = ["-pedantic-errors", "-O2", "-fcf-protection=none"]


def header(off: int, x: int, y: int) -> bytes:
    fields = "int y; struct Inner inner;" if off else "struct Inner inner; int y;"
    values = f"{y}, {{ {x} }}" if off else f"{{ {x} }}, {y}"
    return (
        "struct Inner { int x; };\n"
        f"struct Pair {{ {fields} }};\n"
        f"static const struct Pair pair = {{ {values} }};\n"
        "#define LOCAL\n"
    ).encode("ascii")


SOURCES = {
    "client.txt": CLIENT,
    "data.txt": DATA,
    "reader.txt": READER,
    "layout.txt": LAYOUT,
    **{name + ".h": header(*layout) for name, layout in LAYOUTS.items()},
}


def combinations(a: str, b: str) -> tuple[tuple[str, str], ...]:
    return (a, a), (a, b), (b, b)


RUNS = sorted({p for a, b, _ in CASES.values() for p in combinations(a, b)})


def images(name: str, data: bytes, code: bytes) -> tuple[bytes, bytes]:
    off, x, y = LAYOUTS[name]
    check(data == struct.pack("<ii", *((y, x) if off else (x, y))), name)
    check(code == (b"\x8b\x47\x04\xc3" if off else b"\x8b\x07\xc3"), name)
    # dso.executable accepts only its original example. Keep every byte
    # of the original template outside the eight-byte object.
    app = bytearray(dso.executable(struct.pack("<II", 7, 11)))
    app[dso.RECORD : dso.RECORD + 8] = data
    return bytes(app), dso.provider(code, "old")


def compile_one(out: Path, cc: str, std: str, name: str) -> tuple[bytes, bytes, int]:
    out.mkdir(parents=True)
    src = "unit.cpp" if std == "c++17" else "unit.c"
    with TemporaryDirectory() as temp:
        cwd = Path(temp)
        (cwd / "config.h").write_bytes(SOURCES[name + ".h"])

        def invoke(cmd: list[str]) -> bytes:
            result = run(cmd, cwd)
            check(result.returncode == 0 and not result.stderr, (cmd, result.stderr))
            return result.stdout

        def build(source: bytes, *args: str) -> bytes:
            (cwd / src).write_bytes(source)
            return invoke([cc, "-std=" + std, *FLAGS, src, *args])

        def section(source: bytes, key: str) -> bytes:
            build(source, "-c", "-o", "unit.o")
            invoke(["objcopy", "-O", "binary", "-j", key, "unit.o", "raw"])
            raw = (cwd / "raw").read_bytes()
            (out / key[1:]).write_bytes(raw)
            return raw

        data = section(DATA, ".rodata")
        code = section(READER, ".text")
        (out / "client.i").write_bytes(build(CLIENT, "-E", "-P"))
        build(CLIENT, "-o", "client")
        direct = run(["./client"], cwd)
        check(not direct.stdout and not direct.stderr, name)
        build(LAYOUT, "-o", "client")
        (out / "layout.log").write_bytes(invoke(["./client"]))
        return *images(name, data, code), direct.returncode


def execute(out: Path, app: bytes, lib: bytes, tracer: str) -> int:
    out.mkdir(parents=True)
    with TemporaryDirectory(dir="/tmp") as temp:
        cwd = Path(temp)
        (cwd / "app").write_bytes(app)
        (cwd / "app").chmod(0o700)
        (cwd / dso.SONAME).write_bytes(lib)
        result = subprocess.run(
            [
                tracer,
                "-qq",
                "-e",
                "trace=exit",
                "-o",
                "exit.log",
                "-E",
                "LD_DEBUG=versions,bindings",
                "-E",
                "LD_LIBRARY_PATH=.",
                "./app",
            ],
            env={"LC_ALL": "C"},
            cwd=cwd,
            capture_output=True,
            timeout=15,
        )
        check(not result.stdout and 0 <= result.returncode < 256, result.stderr)
        (out / "loader.log").write_bytes(result.stderr)
        (out / "exit.log").write_bytes((cwd / "exit.log").read_bytes())
        return result.returncode


def fingerprint(root: Path) -> dict[str, str]:
    files = {}
    for path in sorted(root.rglob("*")):
        check(not path.is_symlink(), path)
        if path.is_file() and path != root / "receipt.json":
            files[path.relative_to(root).as_posix()] = sha(path.read_bytes())
    return files


def capture(root: Path) -> None:
    tracer = shutil.which("strace")
    if not tracer:
        raise RuntimeError("strace is required to observe full exit arguments")
    check(
        platform.system() == "Linux"
        and platform.machine() == "x86_64"
        and os.sysconf("SC_PAGE_SIZE") == 4096,
        "requires Linux x86-64 with 4 KiB pages",
    )
    root.mkdir(parents=True)
    (root / "images").mkdir()
    for key, source in SOURCES.items():
        (root / key).write_bytes(source)
    builds = {}
    for label, (cc, std) in BUILDS.items():
        base = root / label
        built = {k: compile_one(base / k, cc, std, k) for k in LAYOUTS}
        outputs = {}
        for name, (app, lib, direct) in built.items():
            for raw in (app, lib):
                path = root / "images" / sha(raw)
                if not path.exists():
                    path.write_bytes(raw)
                check(path.read_bytes() == raw, path)
            outputs[name] = [sha(app), sha(lib), direct]
        exits = {
            f"{a}/{b}": execute(base / "runs" / a / b, built[a][0], built[b][1], tracer)
            for a, b in RUNS
        }
        builds[label] = dict(
            driver=cc,
            standard=std,
            compiler=run([cc, "--version"], base).stdout.decode().splitlines()[0],
            outputs=outputs,
            exits=exits,
        )
    report = dict(
        kernel=platform.release(),
        libc=platform.libc_ver(),
        tracer=run([tracer, "--version"], root).stdout.decode().splitlines()[0],
        objcopy=run(["objcopy", "--version"], root).stdout.decode().splitlines()[0],
        flags=FLAGS,
        cases=CASES,
        builds=builds,
        sha256=fingerprint(root),
    )
    (root / "receipt.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="ascii"
    )


def observed(folder: Path, status: int) -> int:
    trace = (folder / "loader.log").read_text("ascii")
    selected = [
        s.partition("\t")[2]
        for s in trace.splitlines()
        if "libtag." in s or "TAG_" in s or "read_tag" in s
    ]
    check(
        selected
        == [
            "checking for version `TAG_1.0' in file ./libtag.so.1 [0] required by file ./app [0]",
            "binding file ./app [0] to ./libtag.so.1 [0]: normal symbol `read_tag' [TAG_1.0]",
            "calling init: ./libtag.so.1",
        ],
        folder,
    )
    match = re.fullmatch(
        rb"exit\(([0-9]+)\) += \?\n", (folder / "exit.log").read_bytes()
    )
    if not match:
        raise ValueError(folder)
    value = int(match[1])
    check(type(status) is int and status == value % 256, folder)
    return value


def load(root: Path) -> list[Record]:
    """Verify the fixed sources, object bytes, packed files and logs without executing any artifacts."""
    hashes = fingerprint(root)
    report = json.loads((root / "receipt.json").read_bytes())
    check(report["sha256"] == hashes and report["flags"] == FLAGS, "archive hashes")
    check(report["cases"] == json.loads(json.dumps(CASES)), "case matrix")
    check(report["builds"].keys() == BUILDS.keys(), "builds")
    sources = {k: (root / k).read_bytes() for k in SOURCES}
    check(sources == SOURCES, "source mismatch")
    results = []
    for label, build in report["builds"].items():
        base = root / label
        check((build["driver"], build["standard"]) == BUILDS[label], label)
        apps, libs = {}, {}
        check(build["outputs"].keys() == LAYOUTS.keys(), label)
        for name, (off, x, _) in LAYOUTS.items():
            folder = base / name
            layout = (folder / "layout.log").read_bytes()
            check(layout == f"8 4 {off} {4 - off} {x}\n".encode(), folder)
            decls = sources[name + ".h"].removesuffix(b"#define LOCAL\n")
            body = CLIENT.removeprefix(INCLUDE).replace(b"LOCAL", b"")
            check(
                tokens((folder / "client.i").read_bytes()) == tokens(decls + body),
                folder,
            )
            app, lib = images(
                name, (folder / "rodata").read_bytes(), (folder / "text").read_bytes()
            )
            check(build["outputs"][name] == [sha(app), sha(lib), x % 256], folder)
            apps[name] = (root / "images" / sha(app)).read_bytes()
            libs[name] = (root / "images" / sha(lib)).read_bytes()
            check((apps[name], libs[name]) == (app, lib), folder)
        check(
            {p.name for p in (root / "images").iterdir()}
            == {sha(raw) for raw in (*apps.values(), *libs.values())},
            label,
        )
        check(build["exits"].keys() == {f"{a}/{b}" for a, b in RUNS}, label)
        values = {
            (a, b): observed(base / "runs" / a / b, build["exits"][f"{a}/{b}"])
            for a, b in RUNS
        }
        rows = []
        for case, (a, b, expected) in CASES.items():
            measured = tuple(values[p] for p in combinations(a, b))
            check(measured == expected, (label, case, measured))
            rows.append(
                Record(
                    case,
                    sources["client.txt"],
                    sources[a + ".h"],
                    sources[b + ".h"],
                    apps[a],
                    apps[b],
                    libs[a],
                    libs[b],
                    *measured,
                )
            )
        results.append(rows)
    check(all(result == results[0] for result in results), "builds disagree")
    return results[0]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path)
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.out:
        capture(args.out)
    for row in load(args.out or args.replay):
        print(row.name, row.baseline, row.frozen, row.rebuilt)


if __name__ == "__main__":
    main()
