# SPDX-License-Identifier: Apache-2.0
"""Check compiler-selected argument locations against the SysV transition table."""

from __future__ import annotations

import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.sysv_call_allocation import (
    GP_LIMIT,
    SSE_LIMIT,
    Arg,
    allocate,
    certified_transitions,
)
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.mixed_transport import _double, _entry

_TYPES = {
    Arg.INT: "unsigned long",
    Arg.FP: "double",
    Arg.INT_INT: "struct IntInt",
    Arg.INT_FP: "struct IntFp",
    Arg.FP_INT: "struct FpInt",
    Arg.FP_FP: "struct FpFp",
    Arg.MEMORY: "struct Memory",
}

_HEADER = """\
#include <stdio.h>
struct IntInt { struct { unsigned long a, b; } nested; };
struct IntFp  { struct { unsigned long a; double b; } nested; };
struct FpInt  { struct { double a; unsigned long b; } nested; };
struct FpFp   { struct { double a, b; } nested; };
struct Memory { unsigned long a[3]; };
struct Padding { unsigned long a[16]; };
#ifdef __cplusplus
extern "C" {
#endif
"""

# Composition witnesses: each has an earlier spill and at least one later
# aggregate. The bank that did not cause a mixed spill remains usable.
_CONTINUATIONS = (
    (Arg.INT,) * GP_LIMIT + (Arg.INT_FP, Arg.FP),
    (Arg.INT,) * GP_LIMIT + (Arg.FP_FP, Arg.FP),
    (Arg.INT,) * GP_LIMIT + (Arg.INT_FP, Arg.FP, Arg.FP_FP, Arg.INT_INT, Arg.MEMORY),
    (Arg.FP,) * SSE_LIMIT + (Arg.FP_INT, Arg.INT, Arg.INT_INT, Arg.FP_FP, Arg.MEMORY),
    (Arg.MEMORY, Arg.INT_FP, Arg.FP_INT, Arg.INT_INT, Arg.FP_FP) * 3,
    (Arg.INT_FP, Arg.FP_INT, Arg.FP_FP, Arg.INT_INT) * 5,
)


def _coordinates(slot: str) -> int:
    return {"g": 0, "x": GP_LIMIT, "m": GP_LIMIT + SSE_LIMIT}[slot[0]] + int(slot[1:])


def _witnesses() -> tuple[tuple[Arg, ...], ...]:
    suffix = (Arg.INT, Arg.FP, Arg.MEMORY)
    return (
        tuple(
            (Arg.INT,) * s.gp + (Arg.FP,) * s.sse + (arg,) + suffix
            for s, arg in certified_transitions()
        )
        + _CONTINUATIONS
    )


def _markers(arg: Arg, first: int) -> tuple[str, list[int]]:
    encoded = []
    expressions = []
    for i, word in enumerate(arg, start=first):
        if word == "s":
            encoded.append(_double(i))
            expressions.append(f"{i}.0")
        else:
            encoded.append(i)
            expressions.append(f"{i}UL")
    if len(expressions) == 1:
        return expressions[0], encoded
    return "{{" + ", ".join(expressions) + "}}", encoded


def replay(root: Path, compiler: str, language: str) -> dict[str, object]:
    """Use compiled C/C++ callers and capture their released machine inputs."""
    root.mkdir()
    cases = _witnesses()
    if language not in {"c17", "c++17"}:
        raise ValueError(f"unsupported language: {language}")
    capture_words = max(allocate(args)[1].stack for args in cases)
    # A fixed MEMORY argument makes the assembler's capture window readable
    # even when the actual probe uses only registers. Expand it to the same
    # maximum on every generated declaration.
    header = _HEADER.replace("a[16]", f"a[{capture_words}]")
    declarations = []
    aliases: list[str] = []
    calls = []
    expected = []
    for i, args in enumerate(cases):
        name = f"observe_{i}"
        declarations.append(
            f"void {name}({', '.join(_TYPES[arg] for arg in args)}, struct Padding);"
        )
        aliases.extend((f".globl {name}", f".set {name}, inspect"))
        declarations_and_values = []
        markers = []
        used = 0
        for j, arg in enumerate(args):
            value, encoded = _markers(arg, 101 + used)
            declarations_and_values.append(f"{_TYPES[arg]} a{j} = {value};")
            markers.append(encoded)
            used += len(encoded)
        placements, _ = allocate(args)
        coordinates = tuple(
            (_coordinates(slot), marker)
            for slots, values in zip(placements, markers, strict=True)
            for slot, marker in zip(slots, values, strict=True)
        )
        expected.append(coordinates)
        values = ", ".join([*(f"a{j}" for j in range(len(args))), "padding"])
        outputs = ", ".join(f"saved[{index}]" for index, _ in coordinates)
        lines = "%lx " * len(coordinates) + r"\n"
        calls.append(
            "{ "
            + " ".join(declarations_and_values)
            + f' {name}({values}); printf("{lines}", {outputs}); }}'
        )

    program = root / ("caller.cpp" if language == "c++17" else "caller.c")
    program.write_text(
        "\n".join(
            (
                header,
                *declarations,
                "#ifdef __cplusplus",
                "}",
                "#endif",
                f"unsigned long saved[{GP_LIMIT + SSE_LIMIT + capture_words}];",
                "int main(void) { struct Padding padding = {{0}};",
                *calls,
                "return 0; }",
                "",
            )
        ),
        encoding="utf-8",
    )
    assembly = root / "observe.S"
    assembly.write_text(
        _entry(capture_words)
        + "\n".join(aliases)
        + '\n.section .note.GNU-stack,"",@progbits\n',
        encoding="utf-8",
    )
    executable = root / "caller"
    subprocess.run(
        [compiler, f"-std={language}", "-O2", program, assembly, "-o", executable],
        check=True,
        timeout=60,
    )
    output = subprocess.check_output([executable], text=True, timeout=15).splitlines()
    for i, (line, coordinates) in enumerate(zip(output, expected, strict=True)):
        observed = [int(word, 16) for word in line.split()]
        required = [value for _, value in coordinates]
        if observed != required:
            raise ValueError(
                f"{compiler} {language} case {i} {cases[i]}: expected {required}, observed {observed}"
            )
    return {
        "compiler": compiler,
        "language": language,
        "transitions": len(cases) - len(_CONTINUATIONS),
        "continuations": len(_CONTINUATIONS),
        "max_stack_slots": capture_words,
    }


def compare_rollback(
    root: Path,
    compiler: str,
    frontend: str,
    *,
    nested: bool = False,
    packed: bool = False,
) -> dict[str, object]:
    """Check a live L2 change that removes GP demand and shifts a later SSE argument."""
    root.mkdir()
    prefix = GP_LIMIT - int(packed)
    # Keep the replacement's tail register populated by the old caller.
    # After rollback the tail is in XMM0. When Packet uses two SSE slots,
    # XMM2 holds the old caller's second sentinel.
    signature = (
        "int receive("
        + "unsigned long, " * prefix
        + "struct Packet, double, double, double);"
    )
    for label in ("released", "replacement", "control"):
        code_type = "double" if label == "replacement" else "unsigned long"
        if packed:
            modifier = " __attribute__((packed))" if label == "replacement" else ""
            types = f"struct Key {{ double value; }};\nstruct{modifier} Packet {{ unsigned char tag; struct Key payload; }};"
        elif nested:
            types = f"struct Key {{ {code_type} key; }};\nstruct Packet {{ struct Key code; double value; }};"
        else:
            types = f"struct Packet {{ {code_type} key; double value; }};"
        header = f"{types}\n{signature}\n"
        # The neutral relink changes implementation bytes without changing the declaration.
        result = (
            "volatile double saved = tail; return (int)saved;"
            if label == "control"
            else "return (int)tail;"
        )
        implementation = (
            '#include "api.h"\n'
            "int receive("
            + ", ".join(f"unsigned long p{i}" for i in range(prefix))
            + f", struct Packet item, double tail, double first, double second) {{ {result} }}\n"
        )
        _build(root / label, Source(header, implementation), compiler=compiler)

    old = root / "released"
    replacement = root / "replacement"
    control = root / "control"
    if (old / "libpilot.so").read_bytes() == (control / "libpilot.so").read_bytes():
        raise ValueError("rollback control did not change provider bytes")
    caller = old / "old-client.c"
    initializer = (
        "{13, {23.0}}" if packed else "{{13UL}, 23.0}" if nested else "{13UL, 23.0}"
    )
    actual_prefix = ", ".join(str(i + 1) for i in range(prefix))
    caller.write_text(
        '#include "api.h"\n'
        f"int main(void) {{ struct Packet p = {initializer};\n"
        f"    return receive({actual_prefix}, p, 41.0, 17.0, 29.0); }}\n",
        encoding="utf-8",
    )
    executable = (old / "old-client").resolve()
    subprocess.run(
        [compiler, "-std=c17", "-O2", caller.name, "./libpilot.so", "-o", executable],
        cwd=old,
        check=True,
        timeout=30,
    )
    exits = [
        subprocess.run([executable], cwd=provider, timeout=10).returncode
        for provider in (old, replacement, control)
    ]
    if exits != [41, 23 if packed else 29, 41]:
        raise ValueError(f"unexpected frozen rollback client results: {exits}")
    l0 = _scan(old, replacement, frontend, PROFILES["L0"], False)
    l0_neutral = _scan(old, control, frontend, PROFILES["L0"], False)
    changed = _scan(old, replacement, frontend, PROFILES["L2"], False)
    neutral = _scan(old, control, frontend, PROFILES["L2"], False)
    if (
        changed.verdict != "BREAKING"
        or neutral.verdict != "NO_CHANGE"
        or neutral.findings
    ):
        raise ValueError(f"unexpected rollback comparison: {changed}, {neutral}")
    if packed:
        diagnosed = any(
            f.kind == "TYPE_FIELD_OFFSET_CHANGED"
            and f.symbol == "Packet"
            and f.field_name == "payload"
            and "receive" in f.affected_symbols
            for f in changed.findings
        )
    else:
        diagnosed = any(
            f.kind == "VALUE_ABI_TRAIT_CHANGED" and f.symbol == "receive"
            for f in changed.findings
        )
    if not diagnosed:
        raise ValueError(
            f"L2 missed the changed by-value contract of receive: {changed}"
        )
    if l0 != l0_neutral or l0.findings:
        raise ValueError(f"expected the ABI change to be hidden at L0: {l0}")
    return {
        "L0": l0.verdict,
        "L2": changed.verdict,
        "control": neutral.verdict,
        "frozen_exits": exits,
        "findings": sorted(changed.kinds),
    }
