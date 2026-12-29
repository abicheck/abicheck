# SPDX-License-Identifier: Apache-2.0
"""Replay compiler-specific transport for trailing unnamed bit-fields."""

from __future__ import annotations

import csv
import subprocess
from collections.abc import Sequence
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.model.calibration_evidence import PROFILES
from abiforge.run.linux_calibration import _build, _scan
from abiforge.run.mixed_transport import _entry

WITNESS = "sysv-unnamed-bit-field-compiler-transport"
EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_unnamed_bit_fields.csv"
)
_COMPILERS = ("gcc", "clang")
_GNU_STACK = '.section .note.GNU-stack,"",@progbits\n'


def _rows(path: Path) -> list[tuple[int, int, int, str, str]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return [
            (int(width), int(size), int(alignment), gcc, clang)
            for width, size, alignment, gcc, clang in csv.reader(stream)
        ]


def certified_schedule(
    *, compact: bool = False
) -> list[tuple[int, int, int, str, str]]:
    rows = _rows(EXPORT)
    basis = _rows(EXPORT.with_stem(f"{EXPORT.stem}_basis"))
    if [row[0] for row in rows] != [0, 8, 32] or len(basis) != 2:
        raise ValueError("unexpected unnamed bit-field certificate extent")
    if any(row not in rows for row in basis) or {row[3:] for row in basis} != {
        row[3:] for row in rows
    }:
        raise ValueError("unnamed bit-field basis loses a compiler transport pair")
    return basis if compact else rows


def replay(root: Path, compiler: str, language: str) -> dict[str, object]:
    return replay_scalar_carriers(root, compiler, language, certified_schedule())


def replay_scalar_carriers(
    root: Path,
    compiler: str,
    language: str,
    rows: Sequence[tuple[int | str, int, int, str, str]],
    *,
    union: bool = False,
) -> dict[str, object]:
    if compiler not in _COMPILERS or language not in {"c17", "c++17"}:
        raise ValueError(
            f"uncertified unnamed bit-field profile: {compiler} {language}"
        )
    root.mkdir()
    declarations: list[str] = []
    calls: list[str] = []
    aliases: list[str] = []
    registers: dict[int | str, dict[str, str]] = {}
    scalar = "double" if union else "float"
    payload = "0x402a000000000000UL" if union else "0x41500000U"
    tail = "0x4037000000000000UL" if union else "0x41b80000U"
    cast = "" if union else "(unsigned)"
    for index, (width, size, alignment, gcc, clang) in enumerate(rows):
        carrier = gcc if compiler == "gcc" else clang
        if carrier not in {"i", "s"}:
            raise ValueError(f"unknown carrier {carrier}")
        datum = f"{'union' if union else 'struct'} Datum{index}"
        name = "other" if union and width not in {"absent", "0"} else ""
        bit_field = "" if width == "absent" else f"unsigned long {name} : {width};"
        declarations.extend(
            (
                f"{datum} {{ {scalar} value; {bit_field} }};",
                f'CHECK(sizeof({datum}) == {size} && ALIGN({datum}) == {alignment}, "shape");',
                f'CHECK(offsetof({datum}, value) == 0, "value offset");',
                f"extern void inspect_{index}({datum}, {scalar}, unsigned long);",
                f"extern {datum} produce_{index}(void);",
            )
        )
        value_slot, fp_tail, int_tail = (0, 6, 1) if carrier == "i" else (6, 7, 0)
        result = "13.0f" if carrier == "i" else "23.0f"
        registers[width] = {
            "argument": "rdi" if carrier == "i" else "xmm0",
            "result": "rax" if carrier == "i" else "xmm0",
        }
        calls.extend(
            (
                f"{{ {datum} item = {{13.0f}}; inspect_{index}(item, 23.0f, 79UL);",
                f"if ({cast}saved[{value_slot}] != {payload} || "
                f"{cast}saved[{fp_tail}] != {tail} || saved[{int_tail}] != 79UL) "
                f"return {2 * index + 2};",
                f"if (produce_{index}().value != {result}) return {2 * index + 3}; }}",
            )
        )
        aliases.extend(
            (
                f".globl inspect_{index}\n.set inspect_{index}, inspect",
                f".globl produce_{index}\n.set produce_{index}, produce",
            )
        )
    source = root / ("probe.cpp" if language == "c++17" else "probe.c")
    source.write_text(
        "\n".join(
            (
                "#include <stddef.h>",
                "#ifdef __cplusplus",
                "#define ALIGN alignof",
                "#define CHECK static_assert",
                'extern "C" {',
                "#else",
                "#define ALIGN _Alignof",
                "#define CHECK _Static_assert",
                "#endif",
                "unsigned long saved[14];",
                *declarations,
                "#ifdef __cplusplus",
                "}",
                "#endif",
                "int main(void) {",
                *calls,
                "return 0; }",
                "",
            )
        ),
        encoding="utf-8",
    )
    wrapper = root / "observe.S"
    wrapper.write_text(
        "\n".join(
            (
                _entry(0),
                *aliases,
                "produce:",
                *(
                    (
                        "movabsq $0x4037000000000000, %rax",
                        "movq %rax, %xmm0",
                        "movabsq $0x402a000000000000, %rax",
                    )
                    if union
                    else (
                        "movl $0x41b80000, %eax",
                        "movd %eax, %xmm0",
                        "movl $0x41500000, %eax",
                    )
                ),
                "ret",
                _GNU_STACK,
            )
        ),
        encoding="utf-8",
    )
    executable = root / "probe"
    subprocess.run(
        [compiler, f"-std={language}", "-O2", source, wrapper, "-o", executable],
        check=True,
        timeout=40,
    )
    subprocess.run([executable], check=True, timeout=10)
    return {
        "compiler": compiler,
        "version": subprocess.check_output(
            [compiler, "--version"], text=True, timeout=10
        ).splitlines()[0],
        "language": language,
        "arguments": len(rows),
        "results": len(rows),
        "verified_registers": registers,
    }


def _provider(width: int, *, control: bool) -> Source:
    header = (
        f"struct Datum {{ float value; unsigned long : {width}; }};\n"
        "int receive(struct Datum, float, unsigned long);\n"
    )
    body = (
        "volatile float keep = datum.value; return (int)keep;"
        if control
        else "return (int)datum.value;"
    )
    return Source(
        header,
        '#include "api.h"\n'
        f"int receive(struct Datum datum, float fp, unsigned long gp) {{ {body} }}\n",
    )


def frozen_clients(root: Path, frontend: str) -> list[dict[str, object]]:
    results = []
    for width, _, _, gcc, clang in certified_schedule(compact=True):
        pair = root / str(width)
        pair.mkdir(parents=True)
        for compiler in _COMPILERS:
            for use_control in (False, True):
                target = pair / (f"{compiler}-control" if use_control else compiler)
                _build(
                    target,
                    _provider(width, control=use_control),
                    compiler=compiler,
                    extra_flags=("-fcf-protection=none", "-nostdlib"),
                )
        for compiler, new_compiler in (("gcc", "clang"), ("clang", "gcc")):
            old, new, control = (
                pair / compiler,
                pair / new_compiler,
                pair / f"{compiler}-control",
            )
            if (old / "libpilot.so").read_bytes() == (
                control / "libpilot.so"
            ).read_bytes():
                raise ValueError(
                    "unnamed bit-field control did not change provider bytes"
                )
            (old / "client.c").write_text(
                '#include "api.h"\n'
                "int main(void) { struct Datum datum = {13.0f}; "
                "return receive(datum, 23.0f, 0x41b80000UL); }\n",
                encoding="utf-8",
            )
            subprocess.run(
                [
                    compiler,
                    "-std=c17",
                    "-O2",
                    "client.c",
                    "./libpilot.so",
                    "-o",
                    "client",
                ],
                cwd=old,
                check=True,
                timeout=30,
            )
            exits = [
                subprocess.run(
                    [(old / "client").resolve()], cwd=provider, timeout=10
                ).returncode
                for provider in (old, new, control)
            ]
            expected = [13, 23 if gcc != clang else 13, 13]
            if exits != expected:
                raise ValueError(
                    f"{width} {compiler} -> {new_compiler}: expected {expected}, got {exits}"
                )
            l2 = _scan(old, new, frontend, PROFILES["L2"], False)
            neutral = _scan(old, control, frontend, PROFILES["L2"], False)
            if l2 != neutral or l2.findings or l2.verdict != "NO_CHANGE":
                raise ValueError(f"unexpected L2 evidence for {width}: {l2}, {neutral}")
            results.append(
                {
                    "width": width,
                    "old": compiler,
                    "new": new_compiler,
                    "frontend": frontend,
                    "L2": l2.verdict,
                    "frozen_client_verdict": "BREAKING"
                    if exits[0] != exits[1]
                    else "NO_CHANGE",
                    "frozen_exits": exits,
                }
            )
    return results
