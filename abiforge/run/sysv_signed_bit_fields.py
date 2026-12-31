# SPDX-License-Identifier: Apache-2.0
"""Check signed bit-field decoding through separate SysV call boundaries."""

from __future__ import annotations

import csv
import subprocess
from pathlib import Path

from abiforge.model.calibration import Source
from abiforge.run.sysv_bit_field_transport import _compare_replacement

WITNESS = "sysv-named-bit-field-signedness"
EXPORT = (
    Path(__file__).resolve().parents[2] / "formal/fixtures/sysv_signed_bit_fields.csv"
)
WIDTHS = (1, 5, 16, 32)


def _decode(width: int, raw: int) -> tuple[int, int]:
    return (raw - (1 << width) if raw >= (1 << (width - 1)) else raw, raw)


def _read(path: Path) -> list[tuple[int, int, int, int]]:
    with path.open(newline="", encoding="utf-8") as stream:
        return [
            (int(width), int(raw), int(signed), int(unsigned))
            for width, raw, signed, unsigned in csv.reader(stream)
        ]


def certified_probes() -> list[tuple[int, int, int, int]]:
    full = _read(EXPORT)
    expected = []
    for width in WIDTHS:
        for raw in sorted({0, 1 << (width - 1), (1 << width) - 1}):
            expected.append((width, raw, *_decode(width, raw)))
    if full != expected:
        raise ValueError("signed bit-field probes disagree with Lean")
    basis = _read(EXPORT.with_stem(f"{EXPORT.stem}_basis"))
    if (
        len(basis) != 2
        or any(row not in full for row in basis)
        or {signed != unsigned for _, _, signed, unsigned in basis} != {False, True}
    ):
        raise ValueError("signed bit-field basis loses a decoded outcome")
    return full


def replay(root: Path, compiler: str, language: str) -> dict[str, object]:
    if language not in {"c17", "c++17", "c++20"}:
        raise ValueError(f"uncertified signed bit-field language: {language}")
    root.mkdir()
    probes = certified_probes()
    window_path = EXPORT.with_stem("sysv_positioned_bit_fields")
    with window_path.open(newline="", encoding="utf-8") as stream:
        windows = [tuple(map(int, row)) for row in csv.reader(stream)]
    if windows != [
        (width, raw, fill, signed, unsigned)
        for width, raw, signed, unsigned in probes
        for fill in (0, 255)
    ]:
        raise ValueError("positioned bit-field probes disagree with Lean")
    header = [
        "#ifdef __cplusplus",
        "#define CHECK static_assert",
        "#define ALIGN alignof",
        'extern "C" {',
        "#else",
        "#define CHECK _Static_assert",
        "#define ALIGN _Alignof",
        "#endif",
    ]
    providers = ['#include "api.h"']
    instructions = [".text", "integer_carrier:", "movl %edi, %eax", "ret"]
    for width in WIDTHS:
        for sign in ("signed", "unsigned"):
            tag = f"{sign}{width}"
            header.extend(
                (
                    f"struct {tag} {{ {sign} int value : {width}; }};",
                    f'CHECK(sizeof(struct {tag}) == 4 && ALIGN(struct {tag}) == 4, "shape");',
                    f"long read_{tag}(struct {tag});",
                    f"struct {tag} make_{tag}(long);",
                    f"unsigned int raw_arg_{tag}(struct {tag});",
                    f"struct {tag} raw_result_{tag}(unsigned int);",
                    f"struct __attribute__((packed)) positioned_{tag} "
                    f"{{ unsigned long low : 61; {sign} int value : {width}; unsigned int high : 3; }};",
                    f"long read_positioned_{tag}(struct positioned_{tag});",
                )
            )
            providers.extend(
                (
                    f"long read_{tag}(struct {tag} arg) {{ return (long)arg.value; }}",
                    f"struct {tag} make_{tag}(long value) {{ "
                    f"struct {tag} out = {{0}}; out.value = value; return out; }}",
                    f"long read_positioned_{tag}(struct positioned_{tag} arg) {{ return (long)arg.value; }}",
                )
            )
            for name in (f"raw_arg_{tag}", f"raw_result_{tag}"):
                instructions.extend((f".globl {name}", f".set {name}, integer_carrier"))
    header.extend(("#ifdef __cplusplus", "}", "#endif"))
    (root / "api.h").write_text("\n".join(header) + "\n", encoding="utf-8")
    calls = [
        '#include "api.h"',
        "#include <string.h>",
        "static void write_window(void *out, unsigned size, unsigned long raw, unsigned w, unsigned fill) {",
        "  unsigned char *bytes = (unsigned char *)out;",
        "  memset(bytes, fill, size);",
        "  for (unsigned i = 0; i < w; ++i) {",
        "    unsigned bit = 61 + i;",
        "    unsigned char mask = (unsigned char)(1U << (bit % 8));",
        "    if ((raw >> i) & 1UL) bytes[bit / 8] |= mask;",
        "    else bytes[bit / 8] &= (unsigned char)~mask;",
        "  }",
        "}",
        "int main(void) {",
    ]
    for index, (width, raw, signed, unsigned) in enumerate(probes, start=1):
        for sign, value in (("signed", signed), ("unsigned", unsigned)):
            tag = f"{sign}{width}"
            mask = (1 << width) - 1
            calls.extend(
                (
                    f"{{ struct {tag} in = {{0}}; in.value = {value}L;",
                    f"struct {tag} out = make_{tag}({value}L); unsigned int received = 0;",
                    "memcpy(&received, &out, sizeof(received));",
                    f"if (read_{tag}(in) != {value}L || (long)out.value != {value}L "
                    f"|| (received & {mask}U) != {raw}U "
                    f"|| (raw_arg_{tag}(in) & {mask}U) != {raw}U "
                    f"|| (long)raw_result_{tag}({raw}U).value != {value}L) return {index}; }}",
                )
            )
    for width, raw, fill, signed, unsigned in windows:
        for sign, value in (("signed", signed), ("unsigned", unsigned)):
            tag = f"positioned_{sign}{width}"
            calls.extend(
                (
                    f"{{ struct {tag} input;",
                    f"write_window(&input, sizeof(input), {raw}UL, {width}, {fill});",
                    f"if (read_{tag}(input) != {value}L) return 90; }}",
                )
            )
    calls.append("return 0; }")
    suffix = ".cpp" if language.startswith("c++") else ".c"
    client = root / f"client{suffix}"
    provider = root / f"provider{suffix}"
    client.write_text("\n".join(calls) + "\n", encoding="utf-8")
    provider.write_text("\n".join(providers) + "\n", encoding="utf-8")
    registers = root / "registers.S"
    registers.write_text(
        "\n".join((*instructions, '.section .note.GNU-stack,"",@progbits', "")),
        encoding="utf-8",
    )
    executable = root / "probe"
    subprocess.run(
        [
            compiler,
            f"-std={language}",
            "-O2",
            client,
            provider,
            registers,
            "-o",
            executable,
        ],
        check=True,
        timeout=45,
    )
    subprocess.run([executable], check=True, timeout=10)
    return {
        "compiler": compiler,
        "language": language,
        "payloads": len(probes),
        "argument_checks": 2 * len(probes),
        "result_checks": 2 * len(probes),
        "positioned_checks": 2 * len(windows),
    }


def compare_signedness(root: Path, compiler: str, frontend: str) -> dict[str, object]:
    def provider(sign: str, body: str) -> Source:
        header = (
            f"struct Datum {{ {sign} int value : 5; }};\nint receive(struct Datum);\n"
        )
        code = '#include "api.h"\n' + f"int receive(struct Datum item) {{ {body} }}\n"
        return Source(header, code)

    changed, receipt = _compare_replacement(
        root,
        compiler,
        frontend,
        provider("signed", "return 32 + (int)(long)item.value;"),
        provider("unsigned", "return 32 + (int)(long)item.value;"),
        provider("signed", "volatile long keep = item.value; return 32 + (int)keep;"),
        "int main(void) { struct Datum low = {3}; struct Datum high = {-1}; "
        "if (receive(low) != 35) return 1; return receive(high); }\n",
        [31, 63, 31],
        expected_recompiled=63,
    )
    fields = {
        (f.kind, f.symbol, f.field_name, f.old_value, f.new_value, f.affected_symbols)
        for f in changed.findings
    }
    if fields != {
        (
            "TYPE_FIELD_TYPE_CHANGED",
            "Datum",
            "value",
            "int",
            "unsigned int",
            ("receive",),
        )
    }:
        raise ValueError(f"unexpected signed bit-field findings: {changed}")
    return {**receipt, "decoded_high_payload": [-1, 31], "low_payload_preserved": 3}
