# SPDX-License-Identifier: Apache-2.0
"""Check SysV x87 stack operands and ordered ST0/ST1 returns natively."""

from __future__ import annotations

import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.sysv_x87_transport import Fixture, Return, Shape, certified_fixtures
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.mixed_transport import _GP, _double
from abiforge.run.sysv_aggregate_return import (
    _BRIDGE_SIGNATURE,
    _C_LINKAGE,
    _GNU_STACK,
    _bridge,
)

_DECLARATIONS = """\
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#ifdef __cplusplus
#define ALIGN alignof
#define CHECK static_assert
#else
#define ALIGN _Alignof
#define CHECK _Static_assert
#endif
typedef long double _Complex Complex;
struct Single { long double value; };
struct Tagged { unsigned char tag; long double value; };
struct Saved { unsigned long gp[4]; long double fp[2]; };
CHECK(__LDBL_MANT_DIG__ == 64 && sizeof(long double) == 16
      && ALIGN(long double) == 16, "default x87 representation");
CHECK(sizeof(Complex) == 32 && ALIGN(Complex) == 16, "complex layout");
CHECK(sizeof(struct Single) == 16 && ALIGN(struct Single) == 16, "singleton layout");
CHECK(sizeof(struct Tagged) == 32 && ALIGN(struct Tagged) == 16, "tagged layout");
"""
_OPERANDS = {
    Shape.SCALAR: ("long double", "wide == 1.0L", "long double out = 4.0L;"),
    Shape.SINGLETON: (
        "struct Single",
        "wide.value == 1.0L",
        "struct Single out = {4.0L};",
    ),
    Shape.COMPLEX: (
        "Complex",
        "__real__ wide == 1.0L && __imag__ wide == 2.0L",
        "Complex out; __real__ out = 4.0L; __imag__ out = 8.0L;",
    ),
    Shape.TAGGED: (
        "struct Tagged",
        "wide.tag == 11 && wide.value == 1.0L",
        "struct Tagged out = {55, 4.0L};",
    ),
}
_CAPTURE = {
    Return.REAL: ("fstpt 32(%r12)",),
    Return.COMPLEX: ("fstpt 32(%r12)", "fstpt 48(%r12)"),
    Return.BUFFER: (),
}
_CHECKS = {
    Return.REAL: "saved.fp[0] == 4.0L",
    Return.COMPLEX: "saved.fp[0] == 4.0L && saved.fp[1] == 8.0L",
    Return.BUFFER: "out.tag == 55 && out.value == 4.0L && saved.gp[0] == (uintptr_t)&out",
}


def _input(value: int, slot: str) -> str:
    index = int(slot[1:])
    if slot.startswith("g"):
        return f"movq ${value}, %{_GP[index]}"
    return f"movq ${value}, {8 * index}(%rsp)"


def _encoded_real(offset: int, exponent: int) -> tuple[str, ...]:
    return (
        "movabsq $0x8000000000000000, %rax",
        f"movq %rax, {offset}(%rsp)",
        f"movq ${exponent}, {offset + 8}(%rsp)",
    )


def _native_case(f: Fixture, index: int) -> tuple[str, str]:
    prefix, wide, (integer, fp) = f.placements()
    parameters = ", ".join(f"unsigned long p{i}" for i in range(1, len(prefix) + 1))
    sentinels = " && ".join(f"p{i} == {i}" for i in range(1, len(prefix) + 1))
    ty, expected, returned = _OPERANDS[f.shape]
    suffix = "unsigned long marker, double tail"
    callee, bridge = f"x87_{index}", f"observe_{index}"
    source = (
        f"{_C_LINKAGE}{ty} {callee}({parameters}, {ty} wide, {suffix}) {{\n"
        f"  if (!({sentinels} && {expected} && marker == 37 && tail == 77.5)) {{ "
        f'fprintf(stderr, "{callee}: wrong argument placement\\n"); abort(); }}\n'
        f"  {returned} return out;\n"
        "}\n"
        f"{_C_LINKAGE}{_BRIDGE_SIGNATURE.format(bridge)};\n"
        f"static void verify_{index}(void) {{\n"
        "  struct Tagged out = {0, 0}; struct Saved saved = {{0}, {0}};\n"
        f"  {bridge}(&out, saved.gp);\n"
        f"  if (!({_CHECKS[f.result]})) {{ "
        f'fprintf(stderr, "{callee}: wrong return placement\\n"); abort(); }}\n'
        "}\n"
    )
    setup = [_input(value, slot) for value, slot in enumerate(prefix, 1)]
    start = 8 * int(wide[0][1:])
    if f.shape == Shape.TAGGED:
        setup.append(_input(11, wide[0]))
        setup.extend(_encoded_real(start + 16, 0x3FFF))
    else:
        setup.extend(_encoded_real(start, 0x3FFF))
        if f.shape == Shape.COMPLEX:
            setup.extend(_encoded_real(start + 16, 0x4000))
    setup.extend(
        (
            _input(37, integer),
            f"movabsq ${_double(77.5)}, %rax",
            f"movq %rax, %xmm{fp[1:]}",
        )
    )
    words = int(integer[1:]) + 1
    return source, _bridge(
        bridge,
        callee,
        setup,
        stack_bytes=16 * ((words + 1) // 2),
        extra_capture=_CAPTURE[f.result],
    )


def replay(root: Path, compiler: str, language: str) -> dict[str, object]:
    fixtures = certified_fixtures()
    if language not in {"c17", "c++17"}:
        raise ValueError(f"unsupported language: {language}")
    root.mkdir()
    sources, bridges = zip(
        *(_native_case(f, i) for i, f in enumerate(fixtures)), strict=True
    )
    body = (
        "int main(void) {",
        *(f"verify_{i}();" for i in range(len(fixtures))),
        "return 0; }",
    )
    program = root / ("provider.cpp" if language == "c++17" else "provider.c")
    program.write_text(
        "\n".join((_DECLARATIONS, *sources, *body, "")), encoding="utf-8"
    )
    assembly = root / "observe.S"
    assembly.write_text("\n".join((*bridges, _GNU_STACK)), encoding="utf-8")
    executable = root / "observe"
    subprocess.run(
        [compiler, f"-std={language}", "-O2", program, assembly, "-o", executable],
        check=True,
        timeout=60,
    )
    subprocess.run([executable], check=True, timeout=15)
    return {"compiler": compiler, "language": language, "checks": len(fixtures)}


def compare_x87(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    """Replace an x87 result with equal-sized binary128 while reusing the caller."""
    root.mkdir()
    old, replacement, control = (
        root / name for name in ("released", "replacement", "control")
    )
    for provider in (old, replacement, control):
        representation = "__float128" if provider == replacement else "long double"
        header = f"typedef {representation} Real;\nReal produce(void);\n"
        result = (
            "volatile Real result = 4; return result;"
            if provider == control
            else "return 4;"
        )
        _build(
            provider,
            Source(
                header,
                '#include "api.h"\n'
                '_Static_assert(sizeof(Real) == 16 && _Alignof(Real) == 16, "same layout");\n'
                f"Real produce(void) {{ {result} }}\n",
            ),
            compiler=compiler,
        )
    if (old / "libpilot.so").read_bytes() == (control / "libpilot.so").read_bytes():
        raise ValueError("x87 control did not change provider bytes")

    (old / "client.c").write_text(
        '#include "api.h"\n'
        "struct Saved { unsigned long gp[4]; Real fp; };\n"
        f"{_BRIDGE_SIGNATURE.format('observe')};\n"
        "int main(void) { struct Saved saved = {{0}, 0}; observe(0, saved.gp);\n"
        "return saved.fp != 4.0L; }\n",
        encoding="utf-8",
    )
    # Seed ST0 so the replacement leaves a known value there. Reset the
    # probe's x87 stack after reading the top, whichever provider ran.
    assembly = _bridge(
        "observe",
        "produce",
        ["fninit", "fld1"],
        extra_capture=("fstpt 32(%r12)", "fninit"),
    )
    (old / "client.S").write_text(assembly + _GNU_STACK, encoding="utf-8")
    executable = (old / "client").resolve()
    subprocess.run(
        [
            compiler,
            "-std=c17",
            "-O2",
            "client.c",
            "client.S",
            "./libpilot.so",
            "-o",
            executable,
        ],
        cwd=old,
        check=True,
        timeout=30,
    )
    exits = [
        subprocess.run([executable], cwd=provider, timeout=10).returncode
        for provider in (old, replacement, control)
    ]
    if exits != [0, 1, 0]:
        raise ValueError(f"unexpected frozen x87 client outcomes: {exits}")
    l0 = _scan(old, replacement, frontend, PROFILES["L0"], False)
    l0_control = _scan(old, control, frontend, PROFILES["L0"], False)
    changed = _scan(old, replacement, frontend, PROFILES["L2"], False)
    neutral = _scan(old, control, frontend, PROFILES["L2"], False)
    typedef_change = any(
        f.kind == "TYPEDEF_BASE_CHANGED"
        and f.symbol == "Real"
        and (f.old_value, f.new_value) == ("long double", "__float128")
        and "produce" in f.affected_symbols
        for f in changed.findings
    )
    if (
        l0 != l0_control
        or l0.findings
        or changed.verdict != "BREAKING"
        or not typedef_change
    ):
        raise ValueError(f"unexpected x87 evidence: {l0}, {l0_control}, {changed}")
    if neutral.verdict != "NO_CHANGE" or neutral.findings:
        raise ValueError(f"unexpected x87 control evidence: {neutral}")
    return {
        "L0": l0.verdict,
        "L2": changed.verdict,
        "control": neutral.verdict,
        "frozen_exits": exits,
        "findings": sorted(changed.kinds),
    }
