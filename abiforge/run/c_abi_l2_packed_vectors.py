# SPDX-License-Identifier: Apache-2.0
"""Packed x86-64 vector interfaces under the SysV and Microsoft conventions."""

from __future__ import annotations

from .c_abi_l2_probe import Probe

# Preserve the header across every transition, including the controls.
_PACKED = ("-fpack-struct=1",)
_AVX = {
    "old": (*_PACKED, "-mno-avx"),
    "control": (*_PACKED, "-mavx", "-mno-avx"),
    "break": (*_PACKED, "-mavx"),
}
_AVX512 = {
    "old": (*_PACKED, "-mavx"),
    "control": (*_PACKED, "-mavx2"),
    "break": (*_PACKED, "-mavx512f"),
}
OPTIONS = {
    "packed_sysv_vector_argument": _AVX,
    "packed_sysv_vector_return": _AVX,
    "packed_ms_vector_argument": _AVX512,
    "packed_ms_vector_return": _AVX512,
    "packed_ms_vector_record": {
        "old": (*_PACKED, "-mno-avx"),
        "control": (*_PACKED, "-mavx512f"),
    },
    "packed_sysv_vector_prefix": {
        "old": ("-fpack-struct=8", "-mavx"),
        "control": ("-fpack-struct=16", "-mavx"),
        "break": (*_PACKED, "-mavx"),
    },
}


def packed_vector(family: str, changed: bool) -> Probe:
    """Observe lowering, never invoke a mismatched vector interface from C."""
    if family == "packed_sysv_vector_prefix":
        args = ", ".join(
            [*(f"double d{i}" for i in range(7)), "struct Packet p", "Wide v"]
        )
        decl = f"float entry({args})"
        # Packing misaligns weight. The entire packet moves to memory,
        # freeing YMM7 for the final vector at the *same* ISA level.
        return Probe(
            "typedef float Wide __attribute__((vector_size(32)));\n"
            "struct Packet { int tag; double weight; };\n" + decl + ";",
            f"{decl} {{ return v[0] + p.weight; }}\n"
            "int witness(void) { return __builtin_offsetof(struct Packet, weight) == 4 ? 29 : 17; }",
            ir_check=("entry", r"byval\(%struct.Packet\)", changed),
            asm_check=r"%ymm7\b" if changed else r"(?s)\A(?!.*%ymm7\b).*?16\(%rbp\)",
        )

    ms = family.startswith("packed_ms_")
    width = 64 if ms else 32
    returning = family.endswith("_return")
    wrapper = not ms or family.endswith("_record")
    ty = "struct Packet" if wrapper else "Wide"
    header = f"typedef float Wide __attribute__((vector_size({width})));\n"
    if wrapper:
        header += "struct Packet { Wide v; };\n"
    attr = "__attribute__((ms_abi)) " if ms else ""
    decl = attr + (
        f"{ty} entry(const {ty} *p)" if returning else f"float entry({ty} p)"
    )
    body = (
        "return *p;"
        if returning
        else "return p.v[0];"
        if wrapper
        else "return p[0]+p[8];"
    )
    code = f"{decl} {{ {body} }}\n"
    if wrapper:
        code += f'_Static_assert(sizeof(struct Packet) == {width} && _Alignof(struct Packet) == 1, "layout");\n'
    if ms and wrapper:
        # Unlike the raw vector, its wrapper always uses one pointer.
        return Probe(
            header + decl + ";",
            code + "int witness(void) { return 17; }",
            ir_check=("entry", r"win64cc float @entry\(ptr [^,)]*\)", True),
        )
    macro = "__AVX512F__" if ms else "__AVX__"
    code += f"#ifdef {macro}\nint witness(void) {{ return 29; }}\n#else\nint witness(void) {{ return 17; }}\n#endif"
    if ms:
        if returning:
            pattern = r"%zmm0\b" if changed else r"%ymm1\b"
        else:
            pattern = (
                r"(?s)\A(?!.*%rdx\b).*?\(%rcx\), %zmm" if changed else r"\(%rdx\), %ymm"
            )
        return Probe(header + decl + ";", code, asm_check=pattern)
    if returning:
        pattern = r"<8 x float> @entry\(" if changed else r"sret\(%struct.Packet\)"
    else:
        pattern = r"@entry\(<8 x float>" if changed else r"byval\(%struct.Packet\)"
    return Probe(header + decl + ";", code, ir_check=("entry", pattern, True))
