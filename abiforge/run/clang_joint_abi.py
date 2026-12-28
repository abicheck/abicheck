# SPDX-License-Identifier: Apache-2.0
"""Replay combined Clang layout switches and execute a frozen by-value client."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from pathlib import Path
from shutil import which
from typing import Any

from abiforge.checkers.abicheck import verify_release_evidence
from abiforge.checkers.compile_database import database_snapshot
from abiforge.model.clang_joint_abi import (
    TARGETS,
    Cell,
    arguments,
    layout,
    representative,
    schedule,
)
from abiforge.run.clang_abi import _judge
from abiforge.run.clang_abi_fixture import _run
from abiforge.run.clang_abi_verify import check_target
from abiforge.run.clang_frontier import scan
from abiforge.run.linux_calibration import release_sections

HEADER = """enum Kind { Low, High = 255 };
typedef __WCHAR_TYPE__ Letter;
struct Packet { unsigned char tag; enum Kind kind; Letter text; unsigned char tail; };
struct Packet roundtrip(struct Packet p);
"""
PROVIDER = """#include "api.h"
static const unsigned joint_layout[] __attribute__((used)) = {
    sizeof(struct Packet), _Alignof(struct Packet),
    __builtin_offsetof(struct Packet, tag), __builtin_offsetof(struct Packet, kind),
    __builtin_offsetof(struct Packet, text), __builtin_offsetof(struct Packet, tail),
    sizeof(enum Kind), sizeof(Letter)
};
struct Packet roundtrip(struct Packet p) {
    p.tag += 5;
    p.kind = Low;
    p.text += 20;
    p.tail -= 3;
    return p;
}
"""
CLIENT = """#include "api.h"
__attribute__((noinline)) static int verify(void) {
    struct Packet r = roundtrip((struct Packet){29, High, 1234, 31});
    return !(r.tag == 34 && r.kind == Low && r.text == 1254 && r.tail == 28);
}
void _start(void) {
    long status = verify();
#if defined(__aarch64__)
    register long code __asm__("x0") = status;
    register long number __asm__("x8") = 93;
    __asm__ volatile("svc #0" : : "r"(code), "r"(number) : "memory");
#elif defined(__x86_64__)
    __asm__ volatile("syscall" : : "a"(60L), "D"(status) : "rcx", "r11", "memory");
#elif defined(__i386__)
    __asm__ volatile("int $0x80" : : "a"(1), "b"(status) : "memory");
#else
# error Unsupported target
#endif
    __builtin_unreachable();
}
"""

_RESULT = re.compile(r"(void|i\d+|\{[^}]+\}|\[\d+ x i\d+\]) @roundtrip\(")
_ARGUMENT = re.compile(r"^(ptr|i\d+|\[\d+ x i\d+\])(?: |$)")
_ATTRIBUTES = re.compile(r"\b(?:byval|sret)\([^)]*\)|\b(?:inreg|signext|zeroext)\b")


def _signature(ir: str, *, caller: bool) -> dict[str, Any]:
    (line,) = [
        s
        for s in ir.splitlines()
        if "@roundtrip(" in s and (" call " in s if caller else s.startswith("define "))
    ]
    match = _RESULT.search(line)
    if match is None:
        raise ValueError(f"unexpected lowering: {line}")
    tail = line[match.end() :]
    parameters = []
    start = depth = 0
    for i, character in enumerate(tail):
        if depth or character not in ",)":
            depth += int(character in "([{") - int(character in ")]}")
            continue
        argument = tail[start:i].strip()
        start = i + 1
        kind = _ARGUMENT.match(argument)
        if kind is None:
            raise ValueError(f"unexpected lowered argument: {argument}")
        parameters.append([kind.group(1), *_ATTRIBUTES.findall(argument)])
        if character == ")":
            break
    else:
        raise ValueError(f"unterminated argument list: {line}")
    return {"result": match.group(1), "params": parameters}


def _settings(target: str, cell: Cell) -> list[str]:
    return [f"--target={target}", "-std=c17", "-O2", *arguments(cell)]


def _provider(root: Path, driver: str, linker: str, target: str, cell: Cell):
    root.mkdir()
    (root / "api.h").write_text(HEADER, encoding="utf-8")
    (root / "provider.c").write_text(PROVIDER, encoding="utf-8")
    flags = _settings(target, cell)
    command = [driver, *flags, "-fPIC", "-ffreestanding", "-g0", "provider.c"]
    ir = _run([*command, "-S", "-emit-llvm", "-o", "-"], root)
    (line,) = [s for s in ir.splitlines() if s.startswith("@joint_layout =")]
    metrics = [int(n) for n in re.findall(r"i32 (\d+)", line)]
    if metrics != layout(cell):
        raise ValueError(f"{target}/{cell}: unexpected layout {metrics}")
    compile_command = [*command, "-c", "-o", "provider.o"]
    _run(compile_command, root)
    (root / "compile_commands.json").write_text(
        json.dumps(
            [
                {
                    "directory": str(root),
                    "file": "provider.c",
                    "arguments": compile_command,
                }
            ]
        ),
        encoding="utf-8",
    )
    _run(
        [
            driver,
            flags[0],
            f"--ld-path={linker}",
            "-nostdlib",
            "-shared",
            "-s",
            "-Wl,-z,defs",
            "provider.o",
            "-o",
            "lib.so",
        ],
        root,
    )
    release_sections(_run(["readelf", "-SW", "lib.so"], root))
    snapshots = scan(driver, root, [flags[0], *arguments(cell)], False, "probe")
    snapshots["database"] = database_snapshot(root, driver, False, "probe")
    verify_release_evidence(snapshots["database"], "clang")
    return {
        "layout": metrics,
        "transport": _signature(ir, caller=False),
        "sha256": hashlib.sha256((root / "lib.so").read_bytes()).hexdigest(),
    }, snapshots


def _freeze(root: Path, driver: str, target: str):
    (root / "api.h").write_text(HEADER, encoding="utf-8")
    (root / "client.c").write_text(CLIENT, encoding="utf-8")
    command = [
        driver,
        *_settings(target, (0, 0, 0)),
        "-ffreestanding",
        "-fno-pic",
        "client.c",
    ]
    ir = _run([*command, "-S", "-emit-llvm", "-o", "-"], root)
    _run([*command, "-c", "-o", "client.o"], root)
    return _signature(ir, caller=True), root / "client.o"


def replay(
    root: Path,
    driver: str,
    linker: str,
    qemu: str | None,
    *,
    qemu_i386: str | None = None,
    full: bool = False,
):
    emulators = dict(zip(TARGETS[1:], (qemu, qemu_i386), strict=True))
    root = root.resolve()
    results = {}
    for target in TARGETS:
        work = root / target
        work.mkdir()
        caller, client = _freeze(work, driver, target)
        rows = {}
        baseline, old = _provider(work / "release", driver, linker, target, (0, 0, 0))
        if baseline["transport"] != caller:
            raise ValueError(f"{target}: frozen client disagrees with release")
        for cell in schedule(full):
            label = "".join(map(str, cell))
            folder = work / label
            new, snapshots = _provider(folder, driver, linker, target, cell)
            runnable = (
                new["layout"] == baseline["layout"] and new["transport"] == caller
            )
            runtime = "abi-mismatch"
            if runnable:
                _run(
                    [
                        driver,
                        f"--target={target}",
                        f"--ld-path={linker}",
                        "-nostdlib",
                        "-static",
                        "-no-pie",
                        str(client),
                        "provider.o",
                        "-o",
                        "client",
                    ],
                    folder,
                )
                emulator = emulators.get(target)
                if target == TARGETS[0] or emulator:
                    _run([*([emulator] if emulator else []), "./client"], folder)
                    runtime = "passed"
                else:
                    runtime = "emulator-unavailable"
            matched = _judge(old["matched"], snapshots["matched"], include_text=True)
            default = _judge(old["default"], snapshots["default"], include_text=True)
            database = _judge(old["database"], snapshots["database"], include_text=True)
            if database != matched:
                raise ValueError(
                    f"{target}/{label}: compile database differs from explicit flags"
                )
            expected_verdict = "NO_CHANGE" if runnable else "BREAKING"
            if matched["verdict"] != expected_verdict:
                raise ValueError(
                    f"{target}/{label}: L2 differs from the observed contract"
                )
            rows[label] = {
                **new,
                "runtime": runtime,
                "matched": matched,
                "default": default,
                "database": database,
            }
        for cell in schedule(full):
            label = "".join(map(str, cell))
            projected = "".join(map(str, representative(cell)))
            if rows[label] != rows[projected]:
                raise ValueError(
                    f"{target}/{label}: observation differs from {projected}"
                )
        if len({tuple(row["layout"]) for row in rows.values()}) != 8:
            raise ValueError(f"{target}: layouts do not distinguish all keys")
        results[target] = {"release": baseline, "caller": caller, "rows": rows}
    return {
        "compiler": _run([driver, "--version"], root).splitlines()[0],
        "full": full,
        "targets": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--qemu", default="qemu-aarch64")
    parser.add_argument("--qemu-i386", default="qemu-i386")
    args = parser.parse_args()
    driver, linker = which("clang-19"), which("ld.lld-19")
    if not driver or not linker:
        parser.error("Clang 19 and LLD 19 are required")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        check_target(
            _run([driver, "--version"], root).splitlines()[0],
            _run([driver, "-dumpmachine"], root).strip(),
        )
        if "LLD 19." not in _run([linker, "--version"], root):
            parser.error("LLD 19 is required")
        report = replay(
            root,
            driver,
            linker,
            which(args.qemu),
            qemu_i386=which(args.qemu_i386),
            full=args.full,
        )
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
