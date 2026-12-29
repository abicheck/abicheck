# SPDX-License-Identifier: Apache-2.0
"""Check nested aggregate sizes, offsets, and argument transport natively."""

from __future__ import annotations

import struct
import subprocess
from collections.abc import Mapping
from pathlib import Path

from abiforge.model.sysv_aggregate_classification import (
    FIXTURES,
    PACKED_ARRAY_BOUNDARY,
    PACKED_EXPORT,
    PACKED_FIXTURES,
    UNION_EXPORT,
    UNION_FIXTURES,
    ActivePaths,
    Aggregate,
    Array,
    Layout,
    PathStep,
    Scalar,
    Type,
    Union,
    active_paths,
    certified_fixtures,
    layout,
)
from abiforge.model.sysv_call_allocation import GP_LIMIT, SSE_LIMIT, Arg, allocate
from abiforge.run.mixed_transport import _double, _entry
from abiforge.run.sysv_call_allocation import _coordinates

_PRESSURES = ((0, 0), (5, 7), (6, 0), (0, 8), (6, 8))
_Case = tuple[str, str, list[int], int]


def _record_fields(ty: Aggregate) -> str:
    return " ".join(_declare(field, f"f{i}") + ";" for i, field in enumerate(ty.fields))


def _aggregate_prefix(ty: Aggregate) -> str:
    if isinstance(ty, Union):
        return "union"
    return "struct __attribute__((packed))" if ty.packed else "struct"


def _declare(ty: Type, name: str) -> str:
    if isinstance(ty, Scalar):
        return f"{ty.spelling} {name}"
    if isinstance(ty, Array):
        return _declare(ty.element, f"{name}[{ty.count}]")
    return f"{_aggregate_prefix(ty)} {{ {_record_fields(ty)} }} {name}"


def _path(parts: tuple[PathStep, ...]) -> str:
    return "".join(f"[{p}]" if isinstance(p, int) else f".{p}" for p in parts)


def _layout_assertions(name: str, expected: Layout) -> list[str]:
    checks = [
        f'CHECK(sizeof({name}) == {expected.size}, "size");',
        f'CHECK(ALIGN({name}) == {expected.alignment}, "alignment");',
    ]
    checks.extend(
        f'CHECK(offsetof({name}, {_path(leaf.path)[1:]}) == {leaf.offset}, "leaf offset");'
        for leaf in expected.leaves
    )
    return checks


def _leaf_marker(scalar: Scalar, index: int) -> tuple[str, int]:
    value = 21 + index
    if scalar == Scalar.FLOAT:
        encoded = int.from_bytes(struct.pack("<f", value + 0.5), "little")
        return f"{value}.5f", encoded
    if scalar == Scalar.DOUBLE:
        return f"{value}.5", _double(value + 0.5)
    return str(value), value


def _case(
    name: str, expected: Layout, index: int, gp: int, sse: int, active: ActivePaths
) -> _Case:
    transport = expected.transport
    prefix = (Arg.INT,) * gp + (Arg.FP,) * sse
    placements, end = allocate((*prefix, transport, Arg.INT, Arg.FP))
    used, trailing_int, trailing_fp = placements[-3:]
    if transport.payload is None or used[0].startswith("m"):
        lane_slots = dict(enumerate(used))
    else:
        live_lanes = sorted({leaf.offset // 8 for leaf in expected.leaves})
        lane_slots = dict(zip(live_lanes, used, strict=True))

    declare = ", ".join(
        [
            *["unsigned long"] * gp,
            *["double"] * sse,
            name,
            "unsigned long",
            "double",
            "struct Padding",
        ]
    )
    args = ", ".join(
        [*["7UL"] * gp, *["8.0"] * sse, "item", "213UL", "231.0", "padding"]
    )
    assignments = []
    outputs = []
    markers = []
    for leaf_id, leaf in enumerate(expected.leaves):
        if leaf.path not in active:
            continue
        literal, encoded = _leaf_marker(leaf.scalar, leaf_id)
        assignments.append(f"item{_path(leaf.path)} = {literal};")
        offset, byte = divmod(leaf.offset, 8)
        mask = (1 << (8 * leaf.scalar.width)) - 1
        word = f"(saved[{_coordinates(lane_slots[offset])}] >> {byte * 8})"
        if byte + leaf.scalar.width > 8:
            next_word = _coordinates(lane_slots[offset + 1])
            word = f"({word} | (saved[{next_word}] << {(8 - byte) * 8}))"
        outputs.append(f"{word} & 0x{mask:x}UL")
        markers.append(encoded)
    outputs.extend(
        (
            f"saved[{_coordinates(trailing_int[0])}]",
            f"saved[{_coordinates(trailing_fp[0])}]",
        )
    )
    markers.extend((213, _double(231)))
    fmt = "%lx " * len(outputs) + r"\n"
    call = f'{{ {name} item = {{0}}; {" ".join(assignments)} observe_{index}({args}); printf("{fmt}", {", ".join(outputs)}); }}'
    return f"void observe_{index}({declare});", call, markers, end.stack


def replay(
    root: Path,
    compiler: str,
    language: str,
    *,
    packed: bool = False,
    unions: bool = False,
) -> dict[str, object]:
    if language not in {"c17", "c++17"}:
        raise ValueError(f"unsupported language: {language}")
    root.mkdir()
    if packed and unions:
        raise ValueError("packed unions are outside the certified fixtures")
    fixtures: Mapping[str, Aggregate]
    if unions:
        fixtures, layouts = (
            UNION_FIXTURES,
            certified_fixtures(UNION_EXPORT, UNION_FIXTURES),
        )
    elif packed:
        fixtures, layouts = (
            PACKED_FIXTURES,
            certified_fixtures(PACKED_EXPORT, PACKED_FIXTURES),
        )
    else:
        fixtures, layouts = FIXTURES, certified_fixtures()
    body: list[str] = []
    cases: list[tuple[tuple[str, int, int, int], _Case]] = []
    for number, (key, ty) in enumerate(fixtures.items()):
        prefix = _aggregate_prefix(ty)
        name = f"{prefix.split()[0]} Fixture{number}"
        body.append(f"{prefix} Fixture{number} {{ {_record_fields(ty)} }};")
        body.extend(_layout_assertions(name, layouts[key]))
        for variant, active in enumerate(active_paths(ty)):
            for gp, sse in _PRESSURES:
                cases.append(
                    (
                        (key, variant, gp, sse),
                        _case(name, layouts[key], len(cases), gp, sse, active),
                    )
                )

    boundary_declarations: tuple[str, ...] = ()
    boundary_calls: tuple[str, ...] = ()
    if packed:
        name = "struct ArrayBoundary"
        ty = PACKED_ARRAY_BOUNDARY
        body.append(
            f"{_aggregate_prefix(ty)} ArrayBoundary {{ {_record_fields(ty)} }};"
        )
        body.extend(_layout_assertions(name, layout(ty)))
        boundary_declarations = (
            f"void observe_{len(cases)}({name}, unsigned long, struct Padding);",
        )
        boundary_calls = (
            f"{{ {name} item = {{0}}; observe_{len(cases)}(item, 213UL, padding); "
            r'printf("%lx %lx\n", saved[0], saved[2]); }',
        )

    capture_words = max(case[3] for _, case in cases)
    prefix = """\
#include <stddef.h>
#include <stdio.h>
#ifdef __cplusplus
#define ALIGN alignof
#define CHECK static_assert
#else
#define ALIGN _Alignof
#define CHECK _Static_assert
#endif
"""
    program = root / ("caller.cpp" if language == "c++17" else "caller.c")
    program.write_text(
        "\n".join(
            (
                prefix,
                *body,
                f"struct Padding {{ unsigned long reserved[{capture_words}]; }};",
                "#ifdef __cplusplus",
                'extern "C" {',
                "#endif",
                *(case[0] for _, case in cases),
                *boundary_declarations,
                "#ifdef __cplusplus",
                "}",
                "#endif",
                f"unsigned long saved[{GP_LIMIT + SSE_LIMIT + capture_words}];",
                "int main(void) { struct Padding padding = {{0}};",
                *(case[1] for _, case in cases),
                *boundary_calls,
                "return 0; }",
                "",
            )
        ),
        encoding="utf-8",
    )
    assembly = root / "observe.S"
    aliases = "\n".join(
        f".globl observe_{i}\n.set observe_{i}, inspect"
        for i in range(len(cases) + len(boundary_calls))
    )
    assembly.write_text(
        _entry(capture_words) + aliases + '\n.section .note.GNU-stack,"",@progbits\n',
        encoding="utf-8",
    )
    executable = root / "caller"
    subprocess.run(
        [compiler, f"-std={language}", "-O2", program, assembly, "-o", executable],
        check=True,
        timeout=60,
    )
    output = subprocess.check_output([executable], text=True, timeout=15).splitlines()
    boundary: dict[str, str] = {}
    if packed:
        gp0, gp2 = (int(entry, 16) for entry in output.pop().split())
        if (gp0 == 213) == (gp2 == 213):
            raise ValueError(
                f"{compiler} {language}: ambiguous packed array route {(gp0, gp2)}"
            )
        boundary = {
            "packed_array_route": "memory" if gp0 == 213 else "two-gp-registers",
            "compiler_version": subprocess.check_output(
                [compiler, "--version"], text=True, timeout=10
            ).splitlines()[0],
        }
    for line, (signature, (_, _, required, _)) in zip(output, cases, strict=True):
        observed = [int(entry, 16) for entry in line.split()]
        if observed != required:
            raise ValueError(
                f"{compiler} {language} {signature}: expected {required}, observed {observed}"
            )
    return {
        "compiler": compiler,
        "language": language,
        "layouts": len(layouts),
        "captures": len(cases),
        **boundary,
    }
