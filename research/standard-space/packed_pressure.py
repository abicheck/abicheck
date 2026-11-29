"""Measure all eight corners of ordinary-field placement under packing and register pressure."""

import argparse
import itertools
import json
import os
import subprocess
import tempfile
from pathlib import Path

from abiforge.checkers.abicheck import judged, snapshot

# A fixed assembly entry records the SysV argument registers and the words
# immediately above the return address. The caller reserves an extra stack
# argument area with eight trailing integers; only ABI-defined slots are judged.
ENTRY = (
    """
.text
.globl inspect
.type inspect,@function
inspect:
    leaq capture(%rip), %rax
"""
    + "\n".join(
        f"    movq %{reg}, {i * 8}(%rax)"
        for i, reg in enumerate(("rdi", "rsi", "rdx", "rcx", "r8", "r9", "xmm0"))
    )
    + "\n"
    + "\n".join(
        f"    movq {8 + i * 8}(%rsp), %rdx\n    movq %rdx, {(7 + i) * 8}(%rax)"
        for i in range(3)
    )
    + """
    ret
.size inspect,.-inspect
.hidden capture
.section .note.GNU-stack,"",@progbits
"""
)


def corner(root, cc, backend, packed, floating, pressure):
    path = root / f"{int(packed)}-{int(floating)}-{int(pressure)}"
    path.mkdir()
    prefix = "long," * (6 if pressure else 0)
    # Eight trailing words guarantee three readable stack words even if
    # all six integer registers are free at entry (plus the marker argument).
    header = path / "api.h"
    header.write_text(
        "struct "
        + ("__attribute__((packed)) " if packed else "")
        + "Item { char tag; "
        + ("double" if floating else "long")
        + " value; };\n"
        + f"void inspect({prefix}struct Item,"
        + ",".join(["long"] * 9)
        + ");\n"
        "unsigned long word(unsigned);\n"
    )
    (path / "entry.S").write_text(ENTRY)
    (path / "provider.c").write_text(
        '#include "api.h"\nunsigned long capture[10];\n'
        "unsigned long word(unsigned i){return capture[i];}\n"
    )
    so = path / "libcase.so"
    subprocess.run(
        [cc, "-fPIC", "-shared", "-s", "provider.c", "entry.S", "-o", so],
        cwd=path,
        check=True,
    )
    snap = snapshot(
        so, [header], version="1", is_cxx=False, backend=backend, gcc_options=None
    )
    args = (
        (["11L"] * 6 if pressure else []) + ["(struct Item){13,23}", "37L"] + ["0L"] * 8
    )
    src = (
        '#include "api.h"\n#include <stdio.h>\nint main(void){inspect('
        + ",".join(args)
        + '); for(unsigned i=0;i<10;++i) printf("%016lx ",word(i));}'
    )
    subprocess.run(
        [cc, "-std=c17", "-O2", "-x", "c", "-", "-L.", "-lcase", "-o", "client"],
        cwd=path,
        input=src,
        text=True,
        check=True,
    )
    words = [
        int(v, 16)
        for v in subprocess.check_output(
            [path / "client"],
            cwd=path,
            env={**os.environ, "LD_LIBRARY_PATH": str(path)},
            text=True,
        ).split()
    ]
    stack = b"".join(w.to_bytes(8, "little") for w in words[7:])
    memory = pressure or packed
    if memory:
        pos = 1 if packed else 8
        tag, payload = stack[0], int.from_bytes(stack[pos : pos + 8], "little")
    else:
        tag, payload = words[0] & 255, words[6 if floating else 1]
    marker = words[9] if pressure else words[0 if packed else (1 if floating else 2)]
    expected = [13, 0x4037000000000000 if floating else 23, 37]
    actual = [tag, payload, marker]
    if actual != expected:
        raise ValueError((path.name, actual, expected))
    return snap, dict(
        packed=packed,
        floating=floating,
        pressure=pressure,
        placement="stack"
        if memory
        else ("INTEGER/SSE" if floating else "INTEGER/INTEGER"),
        actual=actual,
        expected=expected,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    states = list(itertools.product((False, True), repeat=3))
    with tempfile.TemporaryDirectory() as temp:
        evidence = {s: corner(Path(temp), args.cc, args.backend, *s) for s in states}
        comparisons = []
        for old, new in itertools.product(states, repeat=2):
            if old[2] != new[2]:
                continue
            verdict, _, _, findings = judged(evidence[old][0], evidence[new][0])
            comparisons.append(
                dict(
                    old=old,
                    new=new,
                    verdict=verdict,
                    findings=sorted({(f.kind, f.symbol) for f in findings}),
                )
            )
    args.output.write_text(
        json.dumps(
            dict(
                corners=[evidence[s][1] for s in states],
                comparisons=comparisons,
                backend=args.backend,
            ),
            indent=2,
        )
        + "\n"
    )
    for r in comparisons:
        if r["verdict"] != ("NO_CHANGE" if r["old"] == r["new"] else "BREAKING"):
            raise ValueError(r)


if __name__ == "__main__":
    main()
