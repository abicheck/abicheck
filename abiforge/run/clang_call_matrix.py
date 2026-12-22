# SPDX-License-Identifier: Apache-2.0
"""Build caller and provider independently, without executing mismatched calls."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import tempfile
from itertools import product
from pathlib import Path
from shutil import which
from typing import Any

from abiforge.checkers.abicheck import verify_release_evidence
from abiforge.checkers.compile_database import database_snapshot
from abiforge.model.clang_call_matrix import ARM, FAMILIES, I386, Family
from abiforge.run.clang_abi_fixture import _run
from abiforge.run.clang_abi_verify import check_target
from abiforge.run.clang_frontier import _compare, _provider, scan
from abiforge.run.linux_calibration import release_sections


def _call(ir: str, symbol: str, caller: bool) -> tuple[str, list[str], str]:
    marker = "@" + symbol + "("
    (line,) = [
        line
        for line in ir.splitlines()
        if marker in line
        and (
            (" call " in line or " invoke " in line)
            if caller
            else line.startswith("define ")
        )
    ]
    prefix, tail = line.split(marker, 1)
    args = tail.rsplit(")", 1)[0].split(", ")
    return prefix.split()[-1], args, prefix


def _instructions(assembly: str, name: str) -> str:
    (body,) = re.findall(
        r"^" + re.escape(name) + r":.*?\n(.*?)^\.Lfunc_end", assembly, re.S | re.M
    )
    return body


def _witness(f: Family, ir: str, caller: bool, assembly: str) -> dict[str, str]:
    observed = {}
    for symbol in f.symbols + f.controls:
        ret, args, prefix = _call(ir, symbol, caller)
        if f.target != I386:
            if "sret(" in args[0]:
                if ret != "void":
                    raise ValueError("invalid hidden result")
                ret = "sret"
                args = args[1:]
            kinds = [
                "i64x2" if a.startswith("[2 x i64]") else a.split()[0] for a in args
            ]
            observed[symbol] = "(" + ", ".join(kinds) + ") -> " + ret
            continue
        if symbol == "variadic":
            # The i386 backend ignores inreg on the named variadic argument.
            # Require a stack read in the compiled callee before treating it as stable.
            if caller:
                if "(i32, ...)" not in prefix:
                    raise ValueError("expected variadic call")
            elif "4(%esp)" not in _instructions(assembly, symbol):
                raise ValueError("unexpected variadic lowering")
            observed[symbol] = "variadic stack"
            continue
        regs = sum("inreg" in a.split() for a in args)
        if any("inreg" not in a.split() for a in args[:regs]):
            raise ValueError("unexpected argument order")
        pop = 4 * (len(args) - regs) if "x86_stdcallcc" in prefix else 0
        if not caller:
            (count,) = re.findall(
                r"\bretl(?:[ \t]+\$(\d+))?", _instructions(assembly, symbol)
            )
            if int(count or "0") != pop:
                raise ValueError("machine code disagrees with IR")
        observed[symbol] = f"{'stdcall' if pop else 'cdecl'} {ret}" + (
            f" regparm({regs})" if regs else ""
        )
    return observed


def _build(
    root: Path, driver: str, linker: str, f: Family, index: int, side: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    flags = f.flags(index)
    cpp = f.target != I386
    cmd = _provider(root, driver, f.public_header(index), f.body, flags, cpp, side)
    build = [*cmd, "-c", "-o", "provider.o"]
    _run(build, root)
    (root / "compile_commands.json").write_text(
        json.dumps(
            [{"directory": str(root.resolve()), "file": cmd[-1], "arguments": build}]
        )
    )
    _run(
        [
            driver,
            f.target,
            "provider.o",
            "--ld-path=" + linker,
            "-nostdlib",
            "-shared",
            "-Wl,-z,defs",
            "-s",
            "-o",
            "lib.so",
        ],
        root,
    )
    data = (root / "lib.so").read_bytes()
    bits, machine = (1, 3) if not cpp else (2, 183 if f.target == ARM else 62)
    if (
        data[:6] != b"\x7fELF" + bytes((bits, 1))
        or int.from_bytes(data[18:20], "little") != machine
    ):
        raise ValueError("incorrect ELF target")
    release_sections(_run(["readelf", "-SW", "lib.so"], root))
    exports = {
        line.split()[-1]
        for line in _run(["nm", "-D", "--defined-only", "lib.so"], root).splitlines()
        if line.split()
    }
    if exports != set(f.symbols + f.controls):
        raise ValueError(f"unexpected exports {exports}")
    client = "client.cpp" if cpp else "client.c"
    (root / client).write_text('#include "api.h"\n' + f.client + "\n")
    assembly = "" if cpp else _run([*cmd, "-S", "-o", "-"], root)
    receipt: dict[str, Any] = {
        "flags": flags,
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    for key, source in (("provider", cmd[-1]), ("client", client)):
        ir = _run([*cmd[:-1], source, "-S", "-emit-llvm", "-o", "-"], root)
        receipt[key] = _witness(f, ir, key == "client", assembly)
    if receipt["provider"] != receipt["client"]:
        raise ValueError(f"{f.name} {index}: caller/callee mismatch {receipt}")
    snapshots = scan(driver, root, flags, cpp, side)
    recovered = database_snapshot(root, driver, cpp, side)
    verify_release_evidence(recovered, "clang")
    snapshots["database"] = recovered
    return receipt, snapshots


def measure(
    root: Path, driver: str, linker: str, f: Family, full: bool
) -> dict[str, Any]:
    ids = f.indices(full)
    builds = {}
    snapshots = {}
    for side, index in product(("old", "new"), ids):
        key = side + str(index)
        builds[key], snapshots[key] = _build(
            root / (f.name + key), driver, linker, f, index, side
        )
    rows = {
        f"{i}:{j}": _compare(snapshots[f"old{i}"], snapshots[f"new{j}"])
        for i, j in product(ids, repeat=2)
    }
    return {"builds": builds, "rows": rows}


def audit(root: Path, *, full: bool = False) -> dict[str, Any]:
    driver, linker = which("clang-19"), which("ld.lld-19")
    if not driver or not linker:
        raise ValueError("requires Clang 19 and LLD 19")
    version = _run([driver, "--version"], root).splitlines()[0]
    target = _run([driver, "-dumpmachine"], root).strip()
    check_target(version, target)
    return {
        "compiler": version,
        "target": target,
        "linker": _run([linker, "--version"], root).strip(),
        "full": full,
        "families": {f.name: measure(root, driver, linker, f, full) for f in FAMILIES},
    }


def main() -> None:
    from abiforge.run.clang_call_verify import summarize

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        report = audit(Path(tmp), full=args.full)
    report["summary"] = summarize(report)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(report["summary"])


if __name__ == "__main__":
    main()
