# SPDX-License-Identifier: Apache-2.0
"""Observe split and aggregate signatures with the same frozen callback client."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Any

from abiforge.checkers import abicheck_cli
from abiforge.model.aggregate_boundary import CASES, Boundary, locations
from abiforge.model.call_plan import boundary

GP = ("rdi", "rsi", "rdx", "rcx", "r8", "r9")


def caller(sret: bool) -> str:
    # A C caller passes the callback in rdi. Each slot holds a distinct
    # valid address into pool, observed only as bytes, including for SSE.
    name = "hidden" if sret else "plain"
    asm = [f".globl {name}", f"{name}:", "mov %rdi,%r11", "sub $136,%rsp"]
    for i, reg in enumerate(GP):
        asm.append(f"lea pool+{1 + i}(%rip),%{reg}")
    for i in range(8):
        asm += [
            f"lea pool+{11 + i}(%rip),%rax",
            f"movq %rax,%xmm{i}",
            f"lea pool+{21 + i}(%rip),%rax",
            f"movq %rax,{8 * i}(%rsp)",
        ]
    if sret:
        asm.append("lea 80(%rsp),%rdi")
    asm += ["call *%r11"]
    if sret:
        asm += [
            "cmpq $91,80(%rsp)",
            "jne 1f",
            "cmpq $93,96(%rsp)",
            "jne 1f",
            "xor %eax,%eax",
            "jmp 2f",
            "1: mov $1,%eax",
            "2:",
        ]
    asm += ["add $136,%rsp", "ret"]
    return "\n".join(asm)


def prototype(i: int, case: Boundary, packed: bool) -> str:
    params = [f"long g{k}" for k in range(case.prefix)]
    params += [f"double d{k}" for k in range(case.doubles or 0)]
    mixed = case.doubles is not None
    if packed:
        params.append("struct Mixed value" if mixed else "struct Span value")
    else:
        params.extend(
            [
                "double first" if mixed else "const unsigned char *first",
                "unsigned long count",
            ]
        )
    params.append("unsigned long tail")
    return ("struct Big" if case.sret else "int") + f" f{i}(" + ", ".join(params) + ")"


def write(out: Path) -> None:
    api = """struct Span { const unsigned char *first; unsigned long count; };
struct Mixed { double first; unsigned long count; };
struct Big { long a,b,c; };
"""
    client = [
        '#include "old.h"',
        "unsigned char pool[64];",
        "int plain(void (*)(void)); int hidden(void (*)(void));",
        "int main(void) {",
    ]
    for side in ("old", "new"):
        grouped = side == "new"
        header = [api]
        impl = [
            f'#include "{side}.h"',
            "#include <stdio.h>",
            "#include <string.h>",
            "extern unsigned char pool[64];",
            '_Static_assert(sizeof(struct Span)==16 && sizeof(struct Mixed)==16 && sizeof(long)==8,"requires LP64");',
        ]
        for i, case in enumerate(CASES):
            decl = prototype(i, case, grouped)
            header.append(decl + ";")
            src = "value." if grouped else ""
            ret = "(struct Big){91,92,93}" if case.sret else "0"
            impl.extend(
                [
                    decl + " {",
                    f"unsigned long bits; memcpy(&bits,&{src}first,8);",
                    f'printf("{i} %lu %lu %lu\\n",bits-(unsigned long)pool,{src}count-(unsigned long)pool,tail-(unsigned long)pool);',
                    f"return {ret};",
                    "}",
                ]
            )
            if not grouped:
                wrapper = "hidden" if case.sret else "plain"
                client.append(f"if ({wrapper}((void (*)(void))f{i})) return 1;")
        (out / f"{side}.h").write_text("\n".join(header) + "\n", encoding="utf-8")
        (out / f"{side}.c").write_text("\n".join(impl) + "\n", encoding="utf-8")
    client.append("}")
    (out / "client.c").write_text("\n".join(client) + "\n", encoding="utf-8")
    (out / "calls.S").write_text(
        ".text\n"
        + caller(False)
        + "\n"
        + caller(True)
        + '\n.section .note.GNU-stack,"",@progbits\n',
        encoding="utf-8",
    )


def run(out: Path, cc: str, opt: str) -> list[dict[str, Any]]:
    out = out.resolve()
    target = subprocess.check_output([cc, "-dumpmachine"], text=True).strip()
    if not target.startswith("x86_64-") or "linux" not in target or "x32" in target:
        raise ValueError(target)
    out.mkdir(parents=True)
    write(out)

    def build(*args: str) -> None:
        subprocess.run([cc, opt, *args], cwd=out, check=True)

    build("-c", "client.c", "calls.S")
    observations = {}
    for side in ("old", "new"):
        lib = f"lib{side}_{cc}.so"
        build("-g", "-fPIC", "-shared", side + ".c", "-o", lib)
        build("client.o", "calls.o", str(out / lib), "-o", "client")
        lines = subprocess.check_output([out / "client"], text=True).splitlines()
        if len(lines) != len(CASES):
            raise ValueError("incomplete observations")
        observations[side] = [tuple(map(int, line.split())) for line in lines]
        (out / f"{side}.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    signatures = {}
    if cc == "clang":
        build("-S", "-emit-llvm", "new.c", "-o", "new.ll")
        signatures = {
            int(m[1]): m[0]
            for m in re.finditer(
                r"^define [^\n]*@f(\d+)\([^\n]*", (out / "new.ll").read_text(), re.M
            )
        }
    comparison = abicheck_cli.run(
        out / f"libold_{cc}.so",
        out / f"libnew_{cc}.so",
        out,
        headers=([out / "old.h"], [out / "new.h"]),
    )
    step = comparison.steps[0]
    if step.exit not in abicheck_cli.ANSWER_EXITS or "report" not in comparison.reports:
        raise ValueError(f"abicheck compare failed: {step.stderr_tail}")
    report = abicheck_cli.parse((out / comparison.reports["report"]).read_text())
    reports: dict[str, list[dict[str, Any]]] = {}
    for change in report["changes"]:
        reports.setdefault(change["symbol"], []).append(change)
    results = []
    for i, case in enumerate(CASES):
        before, after = locations(case, False), locations(case, True)
        if observations["old"][i] != (i, *before) or observations["new"][i] != (
            i,
            *after,
        ):
            raise ValueError(f"transport mismatch f{i}")
        if cc == "clang":
            sig = signatures[i]
            if ("byval(" in sig) != (after[0] >= 21) or ("sret(" in sig) != case.sret:
                raise ValueError(sig)
        kinds = [c["kind"] for c in reports.get(f"f{i}", [])]
        if "func_params_changed" not in kinds:
            raise ValueError(f"missing signature finding f{i}: {kinds}")
        results.append(
            dict(
                case=asdict(case),
                old_plan=asdict(boundary(case, False, observations["old"][i][1:])),
                new_plan=asdict(boundary(case, True, observations["new"][i][1:])),
                old=before,
                new=after,
                changed=before != after,
                findings=kinds,
            )
        )
    (out / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--cc", choices=("gcc", "clang"), default="gcc")
    parser.add_argument("--opt", choices=("0", "2"), default="0")
    args = parser.parse_args()
    print(len(run(args.out, args.cc, "-O" + args.opt)))
