# SPDX-License-Identifier: Apache-2.0
"""Probe matching SysV AMD64 callers at the first instruction of inspect()."""

from __future__ import annotations

import json
import struct
import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.mixed_transport import Pressure

_GP = ("rdi", "rsi", "rdx", "rcx", "r8", "r9")


def _entry(
    stack_words: int = 4, *, name: str = "inspect", result: tuple[str, ...] = ()
) -> str:
    # No prologue. Save all argument registers before using rax as scratch.
    code = [".text", f".globl {name}", f".type {name},@function", f"{name}:"]
    for i, reg in enumerate((*_GP, *(f"xmm{j}" for j in range(8)))):
        code.append(f"movq %{reg}, saved+{8 * i}(%rip)")
    for i in range(stack_words):
        code.extend(
            [f"movq {8 * (i + 1)}(%rsp), %rax", f"movq %rax, saved+{112 + 8 * i}(%rip)"]
        )
    return "\n".join([*code, *result, "ret", f".size {name}, .-{name}", ""])


def provider(p: Pressure, *, packed: bool = False, control: bool = False) -> Source:
    attr = " __attribute__((packed))" if packed else ""
    integer = "signed long" if control else "long"
    # Ten dummy arguments ensure at least four stack words even at zero pressure.
    params = (
        [integer] * p.gp
        + ["double"] * p.fp
        + ["struct Item", integer, "double"]
        + ["long"] * 10
    )
    return Source(
        f"struct{attr} Item {{ unsigned char tag; double value; }};\n"
        f"void inspect({', '.join(params)});\nunsigned long word(unsigned);\n",
        '#include "api.h"\n'
        '__attribute__((visibility("hidden"))) unsigned long saved[18];\n'
        "unsigned long word(unsigned i) { return saved[i]; }\n"
        f"__asm__({json.dumps(_entry())});\n",
    )


def _double(value: float) -> int:
    return int.from_bytes(struct.pack("<d", value), "little")


def verify_capture(p: Pressure, packed: bool, words: list[int]) -> None:
    """Check the actual register indices and stack bytes, including rollback."""
    pair, gp, fp = p.routes[3:] if packed else p.routes[:3]
    if len(words) != 18:
        raise ValueError("incomplete register capture")
    stack = b"".join(w.to_bytes(8, "little") for w in words[14:])
    if pair:
        tag, value = words[p.gp] & 255, words[6 + p.fp]
    else:
        offset = 1 if packed else 8
        tag, value = stack[0], int.from_bytes(stack[offset : offset + 8], "little")
    after = 14 if pair else 16
    integer = words[p.gp + pair] if gp else words[after]
    floating = words[6 + p.fp + pair] if fp else words[after + int(not gp)]
    if (tag, value, integer, floating) != (13, _double(23), 37, _double(41)):
        raise ValueError(f"unexpected aggregate or sentinel placement: {p}, {packed=}")


def witness(directory: Path, p: Pressure, packed: bool) -> None:
    args = ["11L"] * p.gp + ["12.0"] * p.fp + ["item", "37L", "41.0"] + ["0L"] * 10
    caller = (
        '#include "api.h"\n#include <stdio.h>\n'
        "int main(void) { struct Item item = {13, 23.0};\n"
        f"inspect({', '.join(args)});\n"
        'for(unsigned i=0;i<18;i++) printf("%lx\\n",word(i)); }\n'
    )
    subprocess.run(
        [
            "gcc",
            "-O2",
            "-std=c17",
            "-x",
            "c",
            "-",
            "-x",
            "none",
            "./libpilot.so",
            "-o",
            "caller",
        ],
        cwd=directory,
        input=caller,
        text=True,
        check=True,
        timeout=30,
    )
    out = subprocess.check_output(["./caller"], cwd=directory, text=True, timeout=10)
    verify_capture(p, packed, [int(w, 16) for w in out.split()])
