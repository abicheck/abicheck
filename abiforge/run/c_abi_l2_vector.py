# SPDX-License-Identifier: Apache-2.0
"""Compiler witnesses for the SysV AMD64 wide-vector call profile."""

from __future__ import annotations

from .c_abi_l2_probe import Probe


def vector_fixture(
    family: str, changed: bool, _control: bool, _stable: str
) -> Probe | None:
    if family == "avx512_vector_return":
        return Probe(
            "typedef float Wide __attribute__((vector_size(64)));\nWide entry(const Wide *p);",
            '_Static_assert(sizeof(Wide) == 64, "vector width");\n'
            "Wide entry(const Wide *p) { return *p; }\n"
            f"int witness(void) {{ return {29 if changed else 17}; }}",
            asm_check=r"%zmm0\b" if changed else r"%xmm3\b",
        )
    counts = {
        "avx_vector_parameter": 0,
        "avx_vector_last_register": 7,
        "avx_vector_exhausted": 8,
    }
    if family not in counts:
        return None
    args = "".join(f"double v{i}, " for i in range(counts[family]))
    declaration = f"float entry({args}Wide value)"
    header = f"typedef float Wide __attribute__((vector_size(32)));\n{declaration};"
    body = (
        '_Static_assert(sizeof(Wide) == 32, "vector width");\n'
        f"{declaration} {{ return value[7]; }}\n"
        f"int witness(void) {{ return {29 if changed else 17}; }}"
    )
    if family == "avx_vector_exhausted":
        return Probe(header, body, asm_check=r"\b(?:leaq|vmovaps)\s+16\(%rbp\)")
    if family == "avx_vector_last_register":
        return Probe(
            header,
            body,
            asm_check=r"%ymm7\b" if changed else r"\b(?:leaq|vmovaps)\s+16\(%rbp\)",
        )
    pattern = r"<8 x float> noundef" if changed else r"byval\(<8 x float>\)"
    return Probe(
        header,
        body,
        ir_check=("entry", rf"^define [^\n]*@entry\([^\n]*{pattern}", True),
    )
