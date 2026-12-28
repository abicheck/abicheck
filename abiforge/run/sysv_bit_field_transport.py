# SPDX-License-Identifier: Apache-2.0
"""Observe native bit masks and arguments/results for default SysV bit-fields."""

from __future__ import annotations

import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.sysv_aggregate_classification import result_registers
from abiforge.model.sysv_bit_field_transport import (
    NEW_WIDTH,
    OLD_WIDTH,
    Layout,
    certified_fixtures,
    layout,
)
from abiforge.model.sysv_call_allocation import GP_LIMIT, SSE_LIMIT, Arg, allocate
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.mixed_transport import _double, _entry
from abiforge.run.sysv_aggregate_classification import _PRESSURES, _leaf_marker
from abiforge.run.sysv_aggregate_return import (
    _BRIDGE_SIGNATURE,
    _GNU_STACK,
    _RESULT_REGS,
    _bridge,
    _inputs,
)
from abiforge.run.sysv_call_allocation import _coordinates

_WORD_MASK = (1 << 64) - 1
_Lanes = dict[int, tuple[int, int]]


def _members(record: Layout) -> str:
    return " ".join(field.declare(i) for i, (field, _) in enumerate(record.fields))


def _argument_case(
    number: int, item: str, record: Layout, gp: int, sse: int, lanes: _Lanes
) -> tuple[str, str, int]:
    prefix = (Arg.INT,) * gp + (Arg.FP,) * sse
    slots, end = allocate((*prefix, record.transport, Arg.INT, Arg.FP))
    used, trailing_int, trailing_fp = slots[-3:]
    coordinates = (
        dict(enumerate(used))
        if used[0].startswith("m")
        else dict(zip(record.lane_indices, used, strict=True))
    )
    checks = [
        f"(saved[{_coordinates(coordinates[lane])}] & {mask}UL) == {bits}UL"
        for lane, (mask, bits) in lanes.items()
    ]
    checks.extend(
        (
            f"saved[{_coordinates(trailing_int[0])}] == 213UL",
            f"saved[{_coordinates(trailing_fp[0])}] == {_double(231)}UL",
        )
    )
    types = [
        *["unsigned long"] * gp,
        *["double"] * sse,
        item,
        "unsigned long",
        "double",
        "struct Padding",
    ]
    args = [*["7UL"] * gp, *["8.0"] * sse, "item", "213UL", "231.0", "padding"]
    return (
        f"void probe_{number}({', '.join(types)});",
        f"probe_{number}({', '.join(args)}); "
        f'check({" && ".join(checks)}, "{item} argument gp={gp} sse={sse}");',
        end.stack,
    )


def _result_case(
    number: int, item: str, record: Layout, lanes: _Lanes
) -> tuple[str, str, str]:
    callee = f"produce_{number}"
    bridge = f"receive_{number}"
    used = result_registers(record.transport)
    checks = ["box.before == 73", "box.after == 97"]
    if used is None:
        checks.append("received[0] == (uintptr_t)&box.item")
        for lane, (mask, bits) in lanes.items():
            width = min(record.size - lane * 8, 8)
            checks.append(
                f"(read_bits(&box.item, {lane * 8}, {width}) & {mask}UL) == {bits}UL"
            )
    else:
        for reg, lane in zip(used, record.lane_indices, strict=True):
            mask, bits = lanes[lane]
            checks.append(
                f"(received[{_RESULT_REGS.index(reg)}] & {mask}UL) == {bits}UL"
            )
    params = ", ".join(f"unsigned long p{i}" for i in range(1, 7))
    valid = " && ".join(f"p{i} == {i}" for i in range(1, 7))
    result_code = (
        f"{item} {callee}({params}, double tail) {{ "
        f'check({valid} && tail == 77.5, "{item} result parameters"); '
        f"return value_{number}(); }}\n"
        f"{_BRIDGE_SIGNATURE.format(bridge)};"
    )
    call = (
        f"struct {{ unsigned long before; {item} item; unsigned long after; }} "
        f"box = {{73, {{0}}, 97}}; unsigned long received[4] = {{0}}; "
        f'{bridge}(&box.item, received); check({" && ".join(checks)}, "{item} result");'
    )
    return result_code, call, _bridge(bridge, callee, _inputs(record.transport))


def _record_source(
    number: int, item: str, record: Layout
) -> tuple[str, _Lanes, list[str]]:
    checks = [
        f'CHECK(sizeof({item}) == {record.size}, "size");',
        f'CHECK(ALIGN({item}) == {record.alignment}, "alignment");',
    ]
    assignments = []
    layout_checks = []
    mask, payload = 0, 0
    for i, (field, start) in enumerate(record.fields):
        if not field.width:
            continue
        full = (1 << field.width) - 1
        value, encoded = _leaf_marker(field.scalar, i)
        if field.bits is not None:
            encoded = (encoded | (1 << (field.width - 1))) & full
            value = f"{encoded}UL"
            expected = (full << start).to_bytes(record.size, "little")
            bytes_literal = ", ".join(map(str, expected))
            layout_checks.append(
                f"{{ {item} probe; memset(&probe, 0, sizeof(probe)); "
                f"probe.f{i} = {full}UL; unsigned char expected[] = {{{bytes_literal}}}; "
                f'check(!memcmp(&probe, expected, sizeof(probe)), "{item} field f{i}"); }}'
            )
        else:
            checks.append(f'CHECK(offsetof({item}, f{i}) == {start // 8}, "offset");')
        assignments.append(f"out.f{i} = {value};")
        mask |= full << start
        payload |= encoded << start
    lanes = {
        lane: (
            (mask >> (lane * 64)) & _WORD_MASK,
            (payload >> (lane * 64)) & _WORD_MASK,
        )
        for lane in record.lane_indices
    }
    code = "\n".join(
        (
            f"{item} {{ {_members(record)} }};",
            *checks,
            f"static {item} value_{number}(void) {{ {item} out = {{0}}; "
            + " ".join(assignments)
            + " return out; }",
        )
    )
    return code, lanes, layout_checks


_PREFIX = """\
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef __cplusplus
#define ALIGN alignof
#define CHECK static_assert
#else
#define ALIGN _Alignof
#define CHECK _Static_assert
#endif
static void check(int ok, const char *context) {
    if (!ok) { fprintf(stderr, "%s\\n", context); exit(1); }
}
static unsigned long read_bits(const void *base, size_t offset, size_t width) {
    unsigned long result = 0;
    memcpy(&result, (const unsigned char *)base + offset, width);
    return result;
}
"""


def replay(root: Path, compiler: str, language: str) -> dict[str, object]:
    if language not in {"c17", "c++17"}:
        raise ValueError(f"unsupported language: {language}")
    root.mkdir()
    layouts = certified_fixtures()
    records, declarations, calls, bridges = [], [], [], []
    argument_count = stack_words = 0
    for number, (name, record) in enumerate(layouts.items()):
        item = f"struct {name.replace('-', '_')}"
        source, lanes, checks = _record_source(number, item, record)
        records.append(source)
        group = [*checks, f"{item} item = value_{number}();"]
        for gp, sse in _PRESSURES:
            declaration, call, stack = _argument_case(
                argument_count, item, record, gp, sse, lanes
            )
            declarations.append(declaration)
            group.append(call)
            stack_words = max(stack_words, stack)
            argument_count += 1
        declaration, call, bridge = _result_case(number, item, record, lanes)
        declarations.append(declaration)
        bridges.append(bridge)
        calls.append("{ " + " ".join((*group, call)) + " }")
    program = root / ("caller.cpp" if language == "c++17" else "caller.c")
    program.write_text(
        "\n".join(
            (
                _PREFIX,
                *records,
                f"struct Padding {{ unsigned long reserved[{stack_words}]; }};",
                "#ifdef __cplusplus",
                'extern "C" {',
                "#endif",
                f"unsigned long saved[{GP_LIMIT + SSE_LIMIT + stack_words}];",
                *declarations,
                "#ifdef __cplusplus",
                "}",
                "#endif",
                "int main(void) { struct Padding padding = {{0}};",
                *calls,
                "return 0; }",
            )
        ),
        encoding="utf-8",
    )
    wrapper = root / "observe.S"
    aliases = (
        f".globl probe_{i}\n.set probe_{i}, inspect" for i in range(argument_count)
    )
    wrapper.write_text(
        "\n".join((_entry(stack_words), *aliases, *bridges, _GNU_STACK)),
        encoding="utf-8",
    )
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
        "arguments": argument_count,
        "results": len(bridges),
    }


def compare_bit_field(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    root.mkdir()
    released, replacement, control = (
        root / name for name in ("released", "replacement", "control")
    )
    for provider in (released, replacement, control):
        record = layout(NEW_WIDTH if provider == replacement else OLD_WIDTH)
        header = f"struct Datum {{ {_members(record)} }};\nint receive(struct Datum);\n"
        body = (
            "volatile unsigned keep = item.f1; return (int)keep;"
            if provider == control
            else "return (int)item.f1;"
        )
        code = '#include "api.h"\n' + f"int receive(struct Datum item) {{ {body} }}\n"
        _build(provider, Source(header, code), compiler=compiler)
    if (released / "libpilot.so").read_bytes() == (
        control / "libpilot.so"
    ).read_bytes():
        raise ValueError("bit-field control did not change provider bytes")
    (released / "client.c").write_text(
        '#include "api.h"\n'
        "int main(void) { struct Datum item = {3, 22}; return receive(item); }\n",
        encoding="utf-8",
    )
    subprocess.run(
        [compiler, "-std=c17", "-O2", "client.c", "./libpilot.so", "-o", "client"],
        cwd=released,
        check=True,
        timeout=30,
    )
    executable = (released / "client").resolve()
    exits = [
        subprocess.run([executable], cwd=provider, timeout=10).returncode
        for provider in (released, replacement, control)
    ]
    if exits != [22, 11, 22]:
        raise ValueError(f"unexpected frozen bit-field client outcomes: {exits}")
    l0 = _scan(released, replacement, frontend, PROFILES["L0"], False)
    l0_control = _scan(released, control, frontend, PROFILES["L0"], False)
    changed = _scan(released, replacement, frontend, PROFILES["L2"], False)
    neutral = _scan(released, control, frontend, PROFILES["L2"], False)
    resized = any(
        finding.kind == "FIELD_BITFIELD_CHANGED"
        and finding.symbol == "Datum"
        and finding.field_name == "f0"
        and (finding.old_value, finding.new_value) == ("bits=7", "bits=8")
        for finding in changed.findings
    )
    moved = any(
        finding.kind == "TYPE_FIELD_OFFSET_CHANGED"
        and finding.symbol == "Datum"
        and finding.field_name == "f1"
        and (finding.old_value, finding.new_value) == ("7", "8")
        and "receive" in finding.affected_symbols
        for finding in changed.findings
    )
    if (
        l0 != l0_control
        or l0.findings
        or not resized
        or not moved
        or changed.verdict != "BREAKING"
    ):
        raise ValueError(
            f"unexpected bit-field evidence: {l0}, {l0_control}, {changed}"
        )
    if neutral.verdict != "NO_CHANGE" or neutral.findings:
        raise ValueError(f"unexpected bit-field control evidence: {neutral}")
    return {
        "L0": l0.verdict,
        "L2": changed.verdict,
        "control": neutral.verdict,
        "frozen_exits": exits,
        "findings": sorted(changed.kinds),
        "old_new_width": [7, 8],
        "old_new_offset": [7, 8],
    }
