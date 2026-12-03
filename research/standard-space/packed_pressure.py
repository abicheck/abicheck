"""Measure all eight corners of aggregate placement under packing and register pressure."""

import argparse
import itertools
import json
import os
import subprocess
import tempfile
from pathlib import Path

from abiforge.checkers.abicheck import CHECKER, snapshot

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


def corner(root, cc, backend, packed, floating, pressure, *, bitfields=False):
    path = root / f"{int(packed)}-{int(floating)}-{int(pressure)}"
    path.mkdir()
    prefix = "long," * (6 if pressure else 0)
    # Eight trailing words guarantee three readable stack words even if
    # all six integer registers are free at entry (plus the marker argument).
    header = path / "api.h"
    header.write_text(
        "struct "
        + ("__attribute__((packed)) " if packed else "")
        + "Item { "
        + (
            "unsigned lead:28; unsigned tag:8; unsigned end:4; "
            if bitfields
            else "char tag; "
        )
        + ("double" if floating else "long")
        + " value; };\n"
        + f"void inspect({prefix}struct Item,"
        + ",".join(["long"] * 9)
        + ");\n"
        "unsigned long word(unsigned);\n"
        + ("const struct Item *item(void);\n" if bitfields else "")
    )
    (path / "entry.S").write_text(ENTRY)
    sample = "{.lead=0x1234567, .tag=0xad, .end=6, .value=23}"
    (path / "provider.c").write_text(
        '#include "api.h"\nunsigned long capture[10];\n'
        "unsigned long word(unsigned i){return capture[i];}\n"
        + (
            "const struct Item *item(void){static const struct Item x="
            + sample
            + ";return &x;}"
            if bitfields
            else ""
        )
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
    argument = "(struct Item)" + (sample if bitfields else "{13,23}")
    args = (["11L"] * 6 if pressure else []) + [argument, "37L"] + ["0L"] * 8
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
        pos = (5 if bitfields else 1) if packed else 8
        tag, payload = stack[0], int.from_bytes(stack[pos : pos + 8], "little")
    else:
        tag, payload = words[0] & 255, words[6 if floating else 1]
    if bitfields:
        first_word = words[7] if memory else words[0]
        tag = (first_word >> (28 if packed else 32)) & 255
        if (first_word & 0xFFFFFFF) != 0x1234567 or (
            first_word >> (36 if packed else 40)
        ) & 15 != 6:
            raise ValueError(("bit-field payload", path, first_word))
        subprocess.run(
            [cc, "-std=c17", "-x", "c", "-", "-L.", "-lcase", "-o", "reader"],
            cwd=path,
            text=True,
            check=True,
            input='#include "api.h"\n#include <stdio.h>\nint main(void){printf("%u", item()->tag);}',
        )
    marker = words[9] if pressure else words[0 if packed else (1 if floating else 2)]
    expected = [173 if bitfields else 13, 0x4037000000000000 if floating else 23, 37]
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
    parser.add_argument("--bitfields", action="store_true")
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    states = list(itertools.product((False, True), repeat=3))
    with tempfile.TemporaryDirectory() as temp:
        evidence = {
            s: corner(Path(temp), args.cc, args.backend, *s, bitfields=args.bitfields)
            for s in states
        }

        def directory(state):
            return Path(temp) / "-".join(str(int(x)) for x in state)

        comparisons = []
        for old, new in itertools.product(states, repeat=2):
            if old[2] != new[2]:
                continue
            _judgement = CHECKER.judge(evidence[old][0], evidence[new][0])
            verdict, _, _, findings = (
                _judgement.verdict,
                _judgement.kinds,
                _judgement.disclosed,
                _judgement.findings,
            )
            comparisons.append(
                dict(
                    old=old,
                    new=new,
                    verdict=verdict,
                    findings=sorted({(f.kind, f.symbol) for f in findings}),
                )
            )
            if args.bitfields:
                observed = int(
                    subprocess.check_output(
                        [directory(old) / "reader"],
                        env={**os.environ, "LD_LIBRARY_PATH": str(directory(new))},
                        timeout=10,
                    )
                )
                # Packed tag occupies bits 28..35, natural tag bits 32..39.
                # The natural object's unused upper nibble before tag is padding.
                # Only the upper four bits of that frozen read are specified.
                mask = 0xF0 if old[0] and not new[0] else 0xFF
                expected_tag = (
                    0xD0
                    if old[0] and not new[0]
                    else 0x6A
                    if new[0] and not old[0]
                    else 0xAD
                )
                if observed & mask != expected_tag:
                    raise ValueError((old, new, observed, expected_tag))
                comparisons[-1].update(
                    frozen_tag=observed, expected_tag=expected_tag, mask=mask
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
        if args.bitfields:
            required = set()
            if r["old"][0] != r["new"][0]:
                required.add(("TYPE_FIELD_OFFSET_CHANGED", "Item"))
            if r["old"][1] != r["new"][1]:
                required.add(("TYPE_FIELD_TYPE_CHANGED", "Item"))
            if not required.issubset(r["findings"]):
                raise ValueError(r)


if __name__ == "__main__":
    main()
