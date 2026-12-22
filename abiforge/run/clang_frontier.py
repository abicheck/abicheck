# SPDX-License-Identifier: Apache-2.0
"""Measure the remaining Clang Linux candidates, including freestanding i386 ELF."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shlex
import subprocess
import tempfile
from pathlib import Path
from shutil import which
from typing import Any

from abiforge.checkers.abicheck import snapshot, verify_release_evidence
from abiforge.model.clang_frontier import (
    I386,
    TRIALS,
    Trial,
    cell_id,
    expected,
    options,
    schedule,
)
from abiforge.model.compiler_inventory import option_inventory
from abiforge.run.clang_abi import _judge
from abiforge.run.clang_abi_fixture import _run
from abiforge.run.clang_abi_limits import probe_limits
from abiforge.run.clang_abi_verify import check_target
from abiforge.run.linux_calibration import release_sections

_HEADER = """struct Packet {char c; double d;};
struct Small {int x;};
struct Small make(int);
int add(int,int);
int __attribute__((cdecl)) read_packet(struct Packet *);
"""
_BODY = """struct Small make(int x){return (struct Small){x};}
int add(int a,int b){return a+b;}
int read_packet(struct Packet*p){return sizeof(*p);}
"""


def scan(cc: str, root: Path, flags: list[str], cpp: bool, side: str) -> dict[str, Any]:
    out = {}
    for channel, args in (
        ("matched", flags),
        ("default", [f for f in flags if f.startswith("--target=")]),
    ):
        # Keep the target in both lanes. Never assume that a 64-bit parse
        # represents a 32-bit library. For -x, a default .h is parsed as C.
        cxx = cpp and (channel == "matched" or "-x" not in flags)
        std = "-std=c++17" if cxx else "-std=c17"
        snap = snapshot(
            root / "lib.so",
            [root / "api.h"],
            version=side,
            is_cxx=cxx,
            backend="clang",
            gcc_options=shlex.join([std, "-O2", *args]),
            compiler=cc,
            public_dump=True,
        )
        verify_release_evidence(snap, "clang")
        out[channel] = snap
    return out


def _result(ir: str) -> str:
    (value,) = re.findall(r"^  ret i(?:32|64) (-?\d+)$", ir, re.M)
    return value


def _transport(ir: str, symbol: str) -> str:
    (line,) = [
        s for s in ir.splitlines() if s.startswith("define ") and f"@{symbol}(" in s
    ]
    cc = "stdcall" if "x86_stdcallcc" in line else "cdecl"
    if "sret(%struct.Small)" in line and "void @make(" in line:
        return cc + " sret"
    if f"i32 @{symbol}(" not in line:
        raise ValueError(line)
    return cc + " i32"


def _provider(
    root: Path, cc: str, header: str, body: str, flags: list[str], cpp: bool, side: str
) -> list[str]:
    root.mkdir()
    (root / "api.h").write_text(header + "\n")
    source = root / ("provider.cpp" if cpp else "provider.c")
    extra = (
        "static __attribute__((used)) int private_revision = 7;"
        if side == "new"
        else ""
    )
    source.write_text('#include "api.h"\n' + body + "\n" + extra + "\n")
    return [
        cc,
        "-std=c++17" if cpp else "-std=c17",
        "-O2",
        "-g0",
        "-fPIC",
        "-Werror",
        *flags,
        source.name,
    ]


def _elf(root: Path, bits: int) -> str:
    release_sections(_run(["readelf", "-SW", "lib.so"], root))
    data = (root / "lib.so").read_bytes()
    if data[:6] != (
        b"\x7fELF\x01\x01" if bits == 32 else b"\x7fELF\x02\x01"
    ) or int.from_bytes(data[18:20], "little") != (3 if bits == 32 else 62):
        raise ValueError("incorrect ELF class or machine")
    return hashlib.sha256(data).hexdigest()


def _compare(old: dict[str, Any], new: dict[str, Any]) -> dict[str, Any]:
    return {channel: _judge(old[channel], new[channel]) for channel in old}


def grid(root: Path, cc: str, full: bool) -> dict[str, Any]:
    rows = {}
    before = {}
    for cell in (None, *schedule(full)):
        key = "old" if cell is None else cell_id(cell)
        work = root / key
        flags = list(options(cell or (0, 0, 0)))
        side = "old" if cell is None else "new"
        cmd = _provider(work, cc, _HEADER, _BODY, flags, False, side)
        _run([*cmd, "-shared", "-nostdlib", "-s", "-o", "lib.so"], work)
        ir = _run([*cmd, "-S", "-emit-llvm", "-o", "-"], work)
        witness = [_transport(ir, "make"), _transport(ir, "add"), _result(ir)]
        if witness != expected(cell or (0, 0, 0)):
            raise ValueError(f"i386 {key} {witness}")
        current = scan(cc, work, flags, False, side)
        row = {"flags": flags, "witness": witness, "sha256": _elf(work, 32)}
        if cell is None:
            before = current
        else:
            row.update(_compare(before, current))
        rows[key] = row
    return rows


def _witness(name: str, ir: str, cmd: list[str], work: Path) -> str:
    if name in ("platform", "target", "flex"):
        return _result(ir)
    if name in ("ignore", "seh", "sjlj"):
        (definition,) = [
            s for s in ir.splitlines() if s.startswith("define ") and "@run(" in s
        ]
        match = re.search(r"personality ptr @__gxx_personality_(\w+)", definition)
        if match and "invoke void %" in ir:
            return match[1]
        if not match and "call void %" in ir and "invoke " not in ir:
            return "none"
        raise ValueError("unexpected EH lowering")
    if name == "destructor":
        (handler,) = re.findall(r"call i32 @((?:__cxa_)?atexit)\(", ir)
        return handler
    if name in ("lto", "microsoft-version"):
        trace = subprocess.run(
            [*cmd, "-###", "-c"],
            cwd=work,
            text=True,
            capture_output=True,
            check=True,
            timeout=30,
        ).stderr
        (version,) = re.findall(r'"-(?:flto|fms-compatibility-version)=([^"]+)"', trace)
        return version
    exports = {
        line.split()[-1]
        for line in _run(["nm", "-D", "--defined-only", "lib.so"], work).splitlines()
        if line.split()
    }
    if name == "legacy-delete":
        return "present" if "_ZdlPv" in exports else "absent"
    (symbol,) = exports
    return symbol


def _build_trial(
    work: Path, cc: str, linker: str, trial: Trial, index: int
) -> tuple[dict[str, Any], dict[str, Any]]:
    flags = trial.flags[index].split()
    cpp = trial.cpp and (trial.name != "language" or index == 1)
    side = "new" if index else "old"
    cmd = _provider(work, cc, trial.header, trial.body, flags, cpp, side)
    if trial.name == "legacy-delete" and index:
        # The strict diagnostic is checked separately. Exercise the legacy
        # spelling as well, allowing only its documented deprecation.
        cmd.insert(1, "-Wno-error=deprecated")
    ir = _run([*cmd, "-S", "-emit-llvm", "-o", "-"], work)
    link = cmd.copy()
    if trial.name == "lto":
        _run([*cmd, "-c", "-o", "provider.o"], work)
        if (work / "provider.o").read_bytes()[:4] != b"BC\xc0\xde":
            raise ValueError("missing bitcode")
        link = [cc, "--ld-path=" + linker, "provider.o"]
    if trial.name in ("ignore", "seh", "sjlj", "destructor"):
        link.append("-lstdc++")
    else:
        link.append("-nostdlib")
    result = subprocess.run(
        [*link, "-shared", "-s", "-Wl,-z,defs", "-o", "lib.so"],
        cwd=work,
        text=True,
        capture_output=True,
        timeout=60,
        env={**os.environ, "LC_ALL": "C"},
    )
    value = _witness(trial.name, ir, cmd, work)
    if value != trial.values[index]:
        raise ValueError(f"{trial.name}: got {value}")
    receipt = {"flags": flags, "witness": value}
    if trial.name == "sjlj" and index:
        if result.returncode != 1 or not all(
            token in result.stderr
            for token in (
                "__gxx_personality_sj0",
                "_Unwind_SjLj_Register",
                "_Unwind_SjLj_Unregister",
            )
        ):
            raise ValueError(f"revisit SJLJ link support: {result.stderr[:240]}")
        return {**receipt, "status": "missing-sjlj-runtime"}, {}
    if result.returncode:
        raise ValueError(result.stderr[:400])
    return {**receipt, "sha256": _elf(work, 32 if I386 in flags else 64)}, scan(
        cc, work, flags, cpp, side
    )


def measure(root: Path, cc: str, linker: str, trial: Trial) -> dict[str, Any]:
    old, before = _build_trial(root / (trial.name + "0"), cc, linker, trial, 0)
    new, after = _build_trial(root / (trial.name + "1"), cc, linker, trial, 1)
    return {"old": old, "new": new, "results": _compare(before, after) if after else {}}


def audit(root: Path, cc: str, *, full: bool = False) -> dict[str, Any]:
    from abiforge.model.clang_frontier import LIMITS

    driver = which(cc)
    linker = which("ld.lld-19")
    if (
        not driver
        or not linker
        or (platform.system(), platform.machine()) != ("Linux", "x86_64")
    ):
        raise ValueError("requires Linux AMD64, Clang 19 and LLD 19")
    inv = option_inventory(driver)
    check_target(inv["compiler"], inv["target"])
    return {
        "compiler": inv["compiler"],
        "target": inv["target"],
        "help_options": inv["options"],
        "linker": _run([linker, "--version"], root).strip(),
        "full": full,
        "limits": probe_limits(root, driver, LIMITS),
        "grid": grid(root, driver, full),
        "trials": {
            trial.name: measure(root, driver, linker, trial) for trial in TRIALS
        },
    }


def main() -> None:
    from abiforge.run.clang_frontier_verify import summarize

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--cc", default="clang-19")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        report = audit(Path(temp), args.cc, full=args.full)
    report["summary"] = summarize(report)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(report["summary"]["i386"], report["summary"]["trials"])


if __name__ == "__main__":
    main()
