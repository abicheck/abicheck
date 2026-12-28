# SPDX-License-Identifier: Apache-2.0
"""Observe native bit masks and arguments/results for default SysV bit-fields."""

from __future__ import annotations

import subprocess
from pathlib import Path

from abiforge.checkers.protocol import Judgement
from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.model.sysv_aggregate_classification import result_registers
from abiforge.model.sysv_bit_field_transport import (
    EXPORT,
    FIXTURES,
    NESTED_EXPORT,
    NESTED_FIXTURES,
    NEW_WIDTH,
    OLD_WIDTH,
    PACKED_EXPORT,
    PACKED_FIXTURES,
    Item,
    Layout,
    certified_basis,
    certified_fixtures,
    declare_members,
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
    number: int, item: str, definition: str, record: Layout
) -> tuple[str, _Lanes, list[str]]:
    checks = [
        f'CHECK(sizeof({item}) == {record.size}, "size");',
        f'CHECK(ALIGN({item}) == {record.alignment}, "alignment");',
    ]
    assignments = []
    layout_checks = []
    mask, payload = 0, 0
    for i, leaf in enumerate(record.fields):
        field, start, path = leaf.field, leaf.start, leaf.path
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
                f"probe.{path} = {full}UL; unsigned char expected[] = {{{bytes_literal}}}; "
                f'check(!memcmp(&probe, expected, sizeof(probe)), "{item} field {path}"); }}'
            )
        else:
            checks.append(f'CHECK(offsetof({item}, {path}) == {start // 8}, "offset");')
        assignments.append(f"out.{path} = {value};")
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
            definition,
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


def replay(
    root: Path,
    compiler: str,
    language: str,
    *,
    nested: bool = False,
    packed: bool = False,
    compact: bool = False,
) -> dict[str, object]:
    if language not in {"c17", "c++17"}:
        raise ValueError(f"unsupported language: {language}")
    if nested and packed:
        raise ValueError("packed nesting is outside the certified bit-field model")
    root.mkdir()
    if packed:
        path, fixtures = PACKED_EXPORT, PACKED_FIXTURES
    elif nested:
        path, fixtures = NESTED_EXPORT, NESTED_FIXTURES
    else:
        path, fixtures = EXPORT, FIXTURES
    layouts = certified_fixtures(path, fixtures, packed=packed)
    arguments = returns = set(layouts)
    if compact:
        arguments = set(certified_basis(path.with_stem(f"{path.stem}_basis"), layouts))
        returns = set(
            certified_basis(path.with_stem(f"{path.stem}_result_basis"), layouts)
        )
        if {layouts[name].transport for name in arguments} != {
            record.transport for record in layouts.values()
        } or {result_registers(layouts[name].transport) for name in returns} != {
            result_registers(record.transport) for record in layouts.values()
        }:
            raise ValueError(f"{path}: compact schedule loses a transport route")
    records, declarations, calls, bridges = [], [], [], []
    argument_count = stack_words = 0
    layout_count = 0
    for number, (name, record) in enumerate(layouts.items()):
        if name not in arguments and name not in returns:
            continue
        layout_count += 1
        tag = name.replace("-", "_")
        item = f"struct {tag}"
        attribute = "__attribute__((packed)) " if packed else ""
        definition = f"struct {attribute}{tag} {{ {declare_members(fixtures[name])} }};"
        source, lanes, checks = _record_source(number, item, definition, record)
        records.append(source)
        group = list(checks)
        if name in arguments:
            group.append(f"{item} item = value_{number}();")
            for gp, sse in _PRESSURES:
                declaration, call, stack = _argument_case(
                    argument_count, item, record, gp, sse, lanes
                )
                declarations.append(declaration)
                group.append(call)
                stack_words = max(stack_words, stack)
                argument_count += 1
        if name in returns:
            declaration, call, bridge = _result_case(number, item, record, lanes)
            declarations.append(declaration)
            bridges.append(bridge)
            group.append(call)
        calls.append("{ " + " ".join(group) + " }")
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
        "layouts": layout_count,
        "arguments": argument_count,
        "results": len(bridges),
    }


def _compare_replacement(
    root: Path,
    compiler: str,
    frontend: str,
    released_source: Source,
    changed_source: Source,
    control_source: Source,
    client: str,
    expected: list[int],
    *,
    expected_recompiled: int | None = None,
    replacement_compiler: str | None = None,
    build_flags: tuple[str, ...] = (),
    expected_l2: str = "BREAKING",
) -> tuple[Judgement, dict[str, object]]:
    root.mkdir()
    released, replacement, control = (
        root / name for name in ("released", "replacement", "control")
    )
    replacement_cc = replacement_compiler or compiler
    for provider, source, provider_cc in (
        (released, released_source, compiler),
        (replacement, changed_source, replacement_cc),
        (control, control_source, compiler),
    ):
        _build(provider, source, compiler=provider_cc, extra_flags=build_flags)
    if (released / "libpilot.so").read_bytes() == (
        control / "libpilot.so"
    ).read_bytes():
        raise ValueError("bit-field control did not change provider bytes")
    for provider, client_cc in ((released, compiler), (replacement, replacement_cc)):
        (provider / "client.c").write_text(
            '#include "api.h"\n' + client, encoding="utf-8"
        )
        subprocess.run(
            [client_cc, "-std=c17", "-O2", "client.c", "./libpilot.so", "-o", "client"],
            cwd=provider,
            check=True,
            timeout=30,
        )
    executable = (released / "client").resolve()
    exits = [
        subprocess.run([executable], cwd=provider, timeout=10).returncode
        for provider in (released, replacement, control)
    ]
    if exits != expected:
        raise ValueError(f"unexpected frozen bit-field client outcomes: {exits}")
    recompiled = subprocess.run(
        [(replacement / "client").resolve()], cwd=replacement, timeout=10
    ).returncode
    if expected_recompiled is None:
        expected_recompiled = expected[0]
    if recompiled != expected_recompiled:
        raise ValueError(
            f"recompiled client observed {recompiled}, expected {expected_recompiled}"
        )
    l0 = _scan(released, replacement, frontend, PROFILES["L0"], False)
    l0_control = _scan(released, control, frontend, PROFILES["L0"], False)
    changed = _scan(released, replacement, frontend, PROFILES["L2"], False)
    neutral = _scan(released, control, frontend, PROFILES["L2"], False)
    if l0 != l0_control or l0.findings or changed.verdict != expected_l2:
        raise ValueError(
            f"unexpected bit-field evidence: {l0}, {l0_control}, {changed}"
        )
    if neutral.verdict != "NO_CHANGE" or neutral.findings:
        raise ValueError(f"unexpected bit-field control evidence: {neutral}")
    return changed, {
        "L0": l0.verdict,
        "L2": changed.verdict,
        "control": neutral.verdict,
        "frozen_exits": exits,
        "recompiled_exit": recompiled,
        "findings": sorted(changed.kinds),
    }


def compare_bit_field(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    def provider(fields: tuple[Item, ...], body: str) -> Source:
        header = f"struct Datum {{ {declare_members(fields)} }};\nint receive(struct Datum);\n"
        code = '#include "api.h"\n' + f"int receive(struct Datum item) {{ {body} }}\n"
        return Source(header, code)

    changed, receipt = _compare_replacement(
        root,
        compiler,
        frontend,
        provider(OLD_WIDTH, "return (int)item.f1;"),
        provider(NEW_WIDTH, "return (int)item.f1;"),
        provider(OLD_WIDTH, "volatile unsigned keep = item.f1; return (int)keep;"),
        "int main(void) { struct Datum item = {3, 22}; return receive(item); }\n",
        [22, 11, 22],
    )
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
    if not resized or not moved:
        raise ValueError(f"missing bit-field width or offset finding: {changed}")
    return {**receipt, "old_new_width": [7, 8], "old_new_offset": [7, 8]}


def compare_nested_bit_field(
    root: Path, compiler: str, frontend: str
) -> dict[str, object]:
    def provider(child: str, body: str) -> Source:
        header = (
            f"struct Payload {{ {child} }};\n"
            "struct Datum { unsigned prefix; struct Payload child; };\n"
            "int receive(struct Datum, double);\n"
        )
        code = (
            '#include "api.h"\n'
            '_Static_assert(sizeof(struct Payload) == 8 && _Alignof(struct Payload) == 4, "child");\n'
            '_Static_assert(sizeof(struct Datum) == 12 && _Alignof(struct Datum) == 4, "parent");\n'
            f"int receive(struct Datum item, double tail) {{ {body} }}\n"
        )
        return Source(header, code)

    old = "float value; unsigned tag : 5;"
    new = "unsigned tag : 5; float value;"
    changed, receipt = _compare_replacement(
        root,
        compiler,
        frontend,
        provider(old, "return (int)item.child.value;"),
        provider(new, "return (int)item.child.value;"),
        provider(old, "volatile float keep = item.child.value; return (int)keep;"),
        # The old caller's XMM0 double has the representation of 23.0f in its low word.
        "int main(void) { struct Datum item = {.prefix = 3, .child = {.value = 13.0f, .tag = 7}}; "
        "return receive(item, 0x1.0000041b80000p0); }\n",
        [13, 23, 13],
    )
    route = next(
        (
            (finding.old_value, finding.new_value)
            for finding in changed.findings
            if finding.kind == "VALUE_ABI_TRAIT_CHANGED" and finding.symbol == "receive"
        ),
        None,
    )
    if route != ("p0:regs(INTEGER,INTEGER)", "p0:regs(INTEGER,SSE)"):
        raise ValueError(f"missing nested bit-field transport finding: {changed}")
    offsets = {
        (finding.field_name, finding.old_value, finding.new_value)
        for finding in changed.findings
        if finding.kind == "TYPE_FIELD_OFFSET_CHANGED"
        and finding.symbol == "Payload"
        and "receive" in finding.affected_symbols
    }
    if offsets != {("value", "0", "32"), ("tag", "32", "0")}:
        raise ValueError(f"unexpected nested bit-field offset findings: {changed}")
    return {
        **receipt,
        "parameter_transport": route,
        "offsets": {"value": [0, 32], "tag": [32, 0]},
    }


def compare_packed_bit_field(
    root: Path, compiler: str, frontend: str
) -> dict[str, object]:
    def provider(width: int, body: str) -> Source:
        header = (
            f"struct __attribute__((packed)) Datum {{ unsigned long prefix : {width}; "
            "float value; unsigned int tail : 3; unsigned long : 0; };\n"
            "int receive(struct Datum, unsigned long);\n"
        )
        code = (
            '#include "api.h"\n'
            '_Static_assert(sizeof(struct Datum) == 16 && _Alignof(struct Datum) == 1, "shape");\n'
            f"int receive(struct Datum item, unsigned long marker) {{ {body} }}\n"
        )
        return Source(header, code)

    changed, receipt = _compare_replacement(
        root,
        compiler,
        frontend,
        provider(33, "return (int)item.value;"),
        provider(31, "return (int)item.value;"),
        provider(33, "volatile float keep = item.value; return (int)keep;"),
        # MEMORY leaves RDI available for the marker. Its high word holds 23.0f.
        "int main(void) { struct Datum item = {.prefix = 3, .value = 13.0f, .tail = 7}; "
        "return receive(item, 0x41b8000000000000UL); }\n",
        [13, 23, 13],
    )
    observations = {
        (
            finding.kind,
            finding.symbol,
            finding.field_name,
            finding.old_value,
            finding.new_value,
        )
        for finding in changed.findings
    }
    expected = {
        ("FIELD_BITFIELD_CHANGED", "Datum", "prefix", "bits=33", "bits=31"),
        ("TYPE_FIELD_OFFSET_CHANGED", "Datum", "value", "40", "32"),
        (
            "VALUE_ABI_TRAIT_CHANGED",
            "receive",
            None,
            "p0:memory",
            "p0:regs(INTEGER,INTEGER)",
        ),
    }
    missing = expected.difference(observations)
    if missing:
        raise ValueError(f"missing packed bit-field findings {missing}: {changed}")
    return {
        **receipt,
        "parameter_transport": ["p0:memory", "p0:regs(INTEGER,INTEGER)"],
        "old_new_width": [33, 31],
        "old_new_offset": [40, 32],
    }
