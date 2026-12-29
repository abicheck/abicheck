# SPDX-License-Identifier: Apache-2.0
"""Observe registers and the caller-provided buffer for ordinary SysV returns."""

from __future__ import annotations

import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.sysv_aggregate_classification import (
    RETURN_FIXTURES,
    UNION_FIXTURES,
    UNION_RETURN_EXPORT,
    ActivePaths,
    Layout,
    active_paths,
    certified_returns,
    result_arguments,
    result_registers,
)
from abiforge.model.sysv_call_allocation import Classified
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.mixed_transport import _GP, _double
from abiforge.run.sysv_aggregate_classification import (
    _aggregate_prefix,
    _layout_assertions,
    _leaf_marker,
    _path,
    _record_fields,
)

_RESULT_REGS = ("rax", "rdx", "xmm0", "xmm1")
_GNU_STACK = '.section .note.GNU-stack,"",@progbits\n'
_C_LINKAGE = '#ifdef __cplusplus\nextern "C"\n#endif\n'
_BRIDGE_SIGNATURE = "void {}(void *destination, unsigned long *saved)"


def _bridge(
    name: str,
    callee: str,
    setup: list[str],
    *,
    stack_bytes: int = 16,
    extra_capture: tuple[str, ...] = (),
) -> str:
    return "\n".join(
        (
            ".text",
            f".globl {name}",
            f".type {name}, @function",
            f"{name}:",
            "pushq %r12",
            f"subq ${stack_bytes}, %rsp",
            "movq %rsi, %r12",
            *setup,
            f"call {callee}@PLT",
            *(f"movq %{reg}, {8 * i}(%r12)" for i, reg in enumerate(_RESULT_REGS)),
            *extra_capture,
            f"addq ${stack_bytes}, %rsp",
            "popq %r12",
            "ret",
            f".size {name}, .-{name}",
            "",
        )
    )


def _inputs(transport: Classified) -> list[str]:
    setup = []
    *integer_slots, floating = result_arguments(transport)
    for value, slot in zip(range(1, 7), integer_slots, strict=True):
        if slot[0] == "g":
            setup.append(f"movq ${value}, %{_GP[int(slot[1:])]}")
        else:
            setup.append(f"movq ${value}, {int(slot[1:]) * 8}(%rsp)")
    setup.extend((f"movabsq ${_double(77.5)}, %rax", f"movq %rax, %xmm{floating[1:]}"))
    return setup


def _result_case(
    number: int, item: str, expected: Layout, active: ActivePaths
) -> tuple[str, str]:
    callee, bridge = f"produce_{number}", f"observe_{number}"
    parameters = ", ".join(f"unsigned long p{i}" for i in range(1, 7))
    valid = " && ".join(f"p{i} == {i}" for i in range(1, 7))
    assignments = []
    checks = []
    registers = result_registers(expected.transport)
    lanes = sorted({leaf.offset // 8 for leaf in expected.leaves})
    returned = dict(zip(lanes, registers, strict=True)) if registers is not None else {}
    for i, leaf in enumerate(expected.leaves):
        if leaf.path not in active:
            continue
        literal, marker = _leaf_marker(leaf.scalar, i)
        path = _path(leaf.path)
        assignments.append(f"out{path} = {literal};")
        if registers is None:
            checks.append(
                f"read_bits(&box.item, {leaf.offset}, {leaf.scalar.width}) == {marker}UL"
            )
        else:
            lane, shift = divmod(leaf.offset, 8)
            index = _RESULT_REGS.index(returned[lane])
            mask = (1 << (8 * leaf.scalar.width)) - 1
            checks.append(f"((saved[{index}] >> {8 * shift}) & {mask}UL) == {marker}UL")

    if registers is None:
        checks.append("saved[0] == (uintptr_t)&box.item")
    valid_result = " && ".join((*checks, "box.before == 73", "box.after == 97"))
    source = (
        f"{_C_LINKAGE}{item} {callee}({parameters}, double tail) {{\n"
        f"  if (!({valid} && tail == 77.5)) {{ "
        f'fprintf(stderr, "{callee}: wrong named arguments\\n"); abort(); }}\n'
        f"  {item} out = {{0}}; {' '.join(assignments)} return out;\n"
        "}\n"
        f"{_C_LINKAGE}{_BRIDGE_SIGNATURE.format(bridge)};\n"
        f"static void verify_{number}(void) {{\n"
        f"  struct {{ unsigned long before; {item} item; unsigned long after; }}\n"
        "    box = {73, {0}, 97}; unsigned long saved[4] = {0};\n"
        f"  {bridge}(&box.item, saved);\n"
        f"  if (!({valid_result})) {{ "
        f'fprintf(stderr, "{callee}: wrong result location\\n"); abort(); }}\n'
        "}\n"
    )
    return source, _bridge(bridge, callee, _inputs(expected.transport))


def replay(
    root: Path, compiler: str, language: str, *, unions: bool = False
) -> dict[str, object]:
    if language not in {"c17", "c++17"}:
        raise ValueError(f"unsupported language: {language}")
    root.mkdir()
    fixtures = UNION_FIXTURES if unions else RETURN_FIXTURES
    layouts = (
        certified_returns(UNION_RETURN_EXPORT, UNION_FIXTURES)
        if unions
        else certified_returns()
    )
    body = [
        "#include <stddef.h>",
        "#include <stdint.h>",
        "#include <stdio.h>",
        "#include <stdlib.h>",
        "#include <string.h>",
        "#ifdef __cplusplus",
        "#define ALIGN alignof",
        "#define CHECK static_assert",
        "#else",
        "#define ALIGN _Alignof",
        "#define CHECK _Static_assert",
        "#endif",
        "static unsigned long read_bits(const void *base, size_t offset, size_t width) {",
        "  unsigned long result = 0;",
        "  memcpy(&result, (const unsigned char *)base + offset, width);",
        "  return result;",
        "}",
    ]
    assembly: list[str] = []
    for i, (name, ty) in enumerate(fixtures.items()):
        prefix = _aggregate_prefix(ty)
        item = f"{prefix.split()[0]} Result{i}"
        body.append(f"{prefix} Result{i} {{ {_record_fields(ty)} }};")
        body.extend(_layout_assertions(item, layouts[name]))
        for active in active_paths(ty):
            source, bridge = _result_case(len(assembly), item, layouts[name], active)
            body.append(source)
            assembly.append(bridge)
    body.extend(
        (
            "int main(void) {",
            *(f"verify_{i}();" for i in range(len(assembly))),
            "return 0; }",
        )
    )
    program = root / ("provider.cpp" if language == "c++17" else "provider.c")
    program.write_text("\n".join(body) + "\n", encoding="utf-8")
    wrapper = root / "observe.S"
    wrapper.write_text("\n".join((*assembly, _GNU_STACK)), encoding="utf-8")
    executable = root / "observe"
    subprocess.run(
        [compiler, f"-std={language}", "-O2", program, wrapper, "-o", executable],
        check=True,
        timeout=60,
    )
    subprocess.run([executable], check=True, timeout=15)
    return {
        "compiler": compiler,
        "language": language,
        "layouts": len(layouts),
        "captures": len(assembly),
    }


def compare_return(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    """Replay a single released caller that requires a packed result buffer."""
    root.mkdir()
    old, replacement, control = (
        root / name for name in ("released", "replacement", "control")
    )
    for provider in (old, replacement, control):
        packed = " __attribute__((packed))" if provider != replacement else ""
        header = f"struct{packed} Result {{ unsigned char tag; double value; }};\nstruct Result produce(void);\n"
        value = "23.0"
        prepare = ""
        if provider == control:
            prepare = "volatile double keep = 23.0; "
            value = "keep"
        code = (
            '#include "api.h"\n'
            f"struct Result produce(void) {{ {prepare}struct Result result = {{13, {value}}}; return result; }}\n"
        )
        _build(provider, Source(header, code), compiler=compiler)
    if (old / "libpilot.so").read_bytes() == (control / "libpilot.so").read_bytes():
        raise ValueError("return control did not change provider bytes")

    (old / "client.c").write_text(
        '#include "api.h"\n'
        "#include <stdint.h>\n"
        f"{_BRIDGE_SIGNATURE.format('observe')};\n"
        "int main(void) { struct Result out = {0, 0}; unsigned long saved[4] = {0};\n"
        "observe(&out, saved);\n"
        "return !(out.tag == 13 && out.value == 23.0 && saved[0] == (uintptr_t)&out); }\n",
        encoding="utf-8",
    )
    (old / "client.S").write_text(
        _bridge("observe", "produce", []) + _GNU_STACK, encoding="utf-8"
    )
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
        raise ValueError(f"unexpected frozen result client outcomes: {exits}")

    l0 = _scan(old, replacement, frontend, PROFILES["L0"], False)
    l0_control = _scan(old, control, frontend, PROFILES["L0"], False)
    changed = _scan(old, replacement, frontend, PROFILES["L2"], False)
    neutral = _scan(old, control, frontend, PROFILES["L2"], False)
    offset = any(
        f.kind == "TYPE_FIELD_OFFSET_CHANGED"
        and f.symbol == "Result"
        and f.field_name == "value"
        and (f.old_value, f.new_value) == ("8", "64")
        and "produce" in f.affected_symbols
        for f in changed.findings
    )
    if l0 != l0_control or l0.findings or not offset or changed.verdict != "BREAKING":
        raise ValueError(f"unexpected return evidence: {l0}, {l0_control}, {changed}")
    if neutral.verdict != "NO_CHANGE" or neutral.findings:
        raise ValueError(f"unexpected return control evidence: {neutral}")
    return {
        "L0": l0.verdict,
        "L2": changed.verdict,
        "control": neutral.verdict,
        "frozen_exits": exits,
        "findings": sorted(changed.kinds),
    }
