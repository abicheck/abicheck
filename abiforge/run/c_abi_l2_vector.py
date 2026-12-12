# SPDX-License-Identifier: Apache-2.0
"""Compiler witnesses for the SysV AMD64 wide-vector call profile."""

from __future__ import annotations

from .c_abi_l2_probe import Probe


def vector_fixture(
    family: str, changed: bool, control: bool, _stable: str
) -> Probe | None:
    if family == "gcc_vector_target_option":
        declaration = "Wide entry(Wide value);"
        if control:
            prototype = (
                '#pragma GCC push_options\n#pragma GCC target("no-avx")\n'
                + declaration
                + "\n#pragma GCC pop_options"
            )
        else:
            target = "avx" if changed else "no-avx"
            prototype = f'__attribute__((target("{target}"))) {declaration}'
        return Probe(
            "typedef float Wide __attribute__((vector_size(32)));\n" + prototype,
            "Wide entry(Wide value) { return value; }\n"
            f"int witness(void) {{ return {29 if changed else 17}; }}",
            asm_check=r"%ymm0\b" if changed else r"%rdi\b",
        )
    if family == "avx_vector_ms_abi_parameter":
        prototype = "__attribute__((ms_abi)) float entry(Wide value)"
        return Probe(
            "typedef float Wide __attribute__((vector_size(32)));\n" + prototype + ";",
            prototype + " { return value[0] + value[7]; }\n"
            f"int witness(void) {{ return {29 if changed else 17}; }}",
            asm_check=(
                r"(?s)\A(?!.*%rdx\b)(?=.*\(%rcx\))(?=.*%ymm\d+\b)"
                if changed
                else r"(?s)\A(?=.*\(%rcx\))(?=.*\(%rdx\))"
            ),
        )
    if family == "avx512_vector_return":
        return Probe(
            "typedef float Wide __attribute__((vector_size(64)));\nWide entry(const Wide *p);",
            '_Static_assert(sizeof(Wide) == 64, "vector width");\n'
            "Wide entry(const Wide *p) { return *p; }\n"
            f"int witness(void) {{ return {29 if changed else 17}; }}",
            asm_check=r"%zmm0\b" if changed else r"%xmm3\b",
        )
    if family in {
        "avx_vector_aggregate_parameter",
        "avx_vector_aggregate_return",
        "avx_vector_nested_aggregate_parameter",
        "avx_vector_nested_aggregate_return",
    }:
        return _vector_aggregate(family, changed)
    if family == "avx_vector_mixed_aggregate":
        return Probe(
            "typedef float Wide __attribute__((vector_size(32)));\n"
            "struct Packet { Wide data; long tag; };\n"
            "struct Packet entry(struct Packet value);",
            '_Static_assert(sizeof(struct Packet) == 64 && _Alignof(struct Packet) == 32, "mixed vector layout");\n'
            "struct Packet entry(struct Packet value) { return value; }\n"
            "int witness(void) { return 17; }",
            client=(
                "int main(void) {\n"
                '    if (!__builtin_cpu_supports("avx")) return witness();\n'
                "    struct Packet p = { .tag = 17 }; return entry(p).tag;\n"
                "}\n"
            ),
            ir_check=(
                "entry",
                r"^define [^\n]*sret\(%struct[.]Packet\)[^\n]*byval\(%struct[.]Packet\)",
                True,
            ),
        )
    if family == "avx_vector_unnamed_variadic":
        return Probe(
            "typedef float Wide __attribute__((vector_size(32)));\nfloat entry(const Wide *value);",
            "#include <stdarg.h>\n"
            "static float read_tail(int marker, ...) {\n"
            "    va_list args; va_start(args, marker);\n"
            "    Wide value = va_arg(args, Wide); va_end(args);\n"
            "    return value[7];\n"
            "}\n"
            "float entry(const Wide *value) { return read_tail(1, *value); }\n"
            "int witness(void) { return 17; }",
            asm_check=r"(?s)mov(?:ups|aps)\s+%[xy]mm\d+,\s*(?:\d+)?\(%rsp\).*?movb\s+[$]0,\s*%al",
        )
    counts = {
        "avx_vector_parameter": 0,
        "avx_vector_named_variadic": 0,
        "avx_vector_last_register": 7,
        "avx_vector_exhausted": 8,
    }
    if family not in counts:
        return None
    args = "".join(f"double v{i}, " for i in range(counts[family]))
    variadic = ", ..." if family == "avx_vector_named_variadic" else ""
    declaration = f"float entry({args}Wide value{variadic})"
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


def _vector_aggregate(family: str, changed: bool) -> Probe:
    returning = family.endswith("_return")
    nested = "_nested_" in family
    member = "inner.data" if nested else "data"
    layout = (
        "struct Inner { Wide data; };\n"
        "typedef struct Inner InnerAlias;\n"
        "struct Packet { InnerAlias inner; };"
        if nested
        else "struct Packet { Wide data; };"
    )
    declaration = (
        "struct Packet entry(void)" if returning else "float entry(struct Packet value)"
    )
    if nested and not returning:
        declaration = "__attribute__((sysv_abi)) " + declaration
    body = "return (struct Packet){0};" if returning else f"return value.{member}[7];"
    qualifier = "sret" if returning else "byval"
    if changed:
        pattern = (
            r"^define [^\n]*<8 x float> @entry\("
            if returning
            else r"^define [^\n]*@entry\(<8 x float>"
        )
    else:
        pattern = rf"^define [^\n]*@entry\([^\n]*\b{qualifier}\(%struct[.]Packet\)"
    return Probe(
        "typedef float Wide __attribute__((vector_size(32)));\n"
        f"{layout}\n{declaration};",
        '_Static_assert(sizeof(struct Packet) == 32 && _Alignof(struct Packet) == 32, "vector aggregate layout");\n'
        f"{declaration} {{ {body} }}\n"
        f"int witness(void) {{ return {29 if changed else 17}; }}",
        ir_check=("entry", pattern, True),
    )
