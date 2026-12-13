# SPDX-License-Identifier: Apache-2.0
"""Compiler witnesses for the SysV AMD64 wide-vector call profile."""

from __future__ import annotations

from .c_abi_l2_probe import Probe, frozen_register_client


def vector_fixture(
    family: str, changed: bool, control: bool, _stable: str
) -> Probe | None:
    if family == "avx_mixed_union_result":
        return _mixed_union_result(changed)
    if family in {
        "avx_vector_target_return",
        "avx512_vector_target_return",
        "avx_vector_target_parameter",
        "avx_vector_target_aggregate_return",
        "avx_vector_target_aggregate_sret",
    }:
        return _clang_target_vector(family, changed, control)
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
    if family in {
        "avx_vector_complex_prefix",
        "avx_vector_complex_exhausted",
        "avx_vector_extended_prefix",
    }:
        return _vector_float_prefix(family, changed)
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
    if family in {
        "avx_vector_array_parameter",
        "avx_vector_array_return",
        "avx_vector_union_parameter",
        "avx_vector_union_return",
        "avx_vector_union_integer_control",
    }:
        return _vector_container(family, changed)
    if family.startswith("avx_vector_overflow_"):
        return _variadic_overflow(int(family.rsplit("_", 1)[1]))
    if family.startswith("avx_vector_mixed_bank_"):
        rollback = family.endswith("_rollback")
        sret = family.endswith("_sret")
        parameters = (
            [f"double f{i}" for i in range(7)]
            + [f"long n{i}" for i in range(6 if rollback else 5)]
            + ["struct Packet packet", "Wide value"]
        )
        returns = "struct Result" if sret else "float"
        declaration = f"{returns} entry({', '.join(parameters)})"
        action = (
            "return (struct Result){(long)value[7], packet.tag, 17};"
            if sret
            else "return value[7] + (float)packet.tag;"
        )
        in_register = changed and (rollback or sret)
        return Probe(
            "typedef float Wide __attribute__((vector_size(32)));\n"
            "struct Packet { long tag; double weight; };\n"
            "struct Result { long a, b, c; };\n"
            f"{declaration};",
            f"{declaration} {{ {action} }}\n"
            f"int witness(void) {{ return {29 if changed else 17}; }}",
            asm_check=(
                r"%ymm7\b" if in_register else r"(?s)\A(?!.*%ymm7\b).*?16\(%rbp\)"
            ),
        )
    counts = {
        "avx_vector_parameter": 0,
        "avx_vector_after_x87": 0,
        "avx_vector_named_variadic": 0,
        "avx_vector_last_register": 7,
        "avx_vector_exhausted": 8,
    }
    if family not in counts:
        return None
    args = "".join(f"double v{i}, " for i in range(counts[family]))
    if family == "avx_vector_after_x87":
        args = "long double guard, "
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
    prefix = r"x86_fp80 noundef [^,]+, " if family == "avx_vector_after_x87" else ""
    return Probe(
        header,
        body,
        ir_check=("entry", rf"^define [^\n]*@entry\({prefix}[^\n]*{pattern}", True),
    )


def _mixed_union_result(changed: bool) -> Probe:
    client = frozen_register_client(
        (
            "pushq %r12",
            "movq %rsp, %r12",
            "andq $-32, %rsp",
            "subq $32, %rsp",
            "movl $0x41e80000, (%rsp)",
            "movq %rsp, %rdi",
        ),
        (
            "cvttss2si (%rsp), %eax",
            "movq %r12, %rsp",
            "popq %r12",
        ),
    ).replace(
        "return observe();",
        'return __builtin_cpu_supports("avx") ? observe() : witness();',
    )
    return Probe(
        "typedef float Wide __attribute__((vector_size(32)));\n"
        "union Packet { Wide vector; float lanes[8]; };\n"
        "union Packet entry(void);",
        '_Static_assert(sizeof(union Packet) == 32, "fixed union extent");\n'
        "union Packet entry(void) { return (union Packet){.lanes = {17.0f}}; }\n"
        f"int witness(void) {{ return {29 if changed else 17}; }}",
        client=client,
        ir_check=(
            "entry",
            r"^define [^\n]*<4 x double> @entry\("
            if changed
            else r"sret\(%union.Packet\)",
            True,
        ),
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


def _vector_container(family: str, changed: bool) -> Probe:
    returning = family.endswith("_return")
    mixed_union = family.endswith("_control")
    is_union = "_union_" in family
    kind = "union" if is_union else "struct"
    record = f"{kind} Packet"
    fields = (
        "Wide value; int code;"
        if mixed_union
        else "Wide value; Wide alias;"
        if is_union
        else "Wide value[1];"
    )
    declaration = f"{record} entry(void)" if returning else f"int entry({record} data)"
    body = (
        f"return ({record}){{0}};"
        if returning
        else "return data.code;"
        if mixed_union
        else "return (int)data.value[0];"
        if is_union
        else "return (int)data.value[0][0];"
    )
    if changed:
        register = "<4 x double>" if is_union else "<8 x float>"
        pattern = (
            rf"^define [^\n]*{register} @entry\("
            if returning
            else rf"^define [^\n]*@entry\({register}"
        )
    else:
        indirect = "sret" if returning else "byval"
        pattern = rf"^define [^\n]*@entry\([^\n]*\b{indirect}\(%{kind}[.]Packet\)"
    return Probe(
        "typedef float Wide __attribute__((vector_size(32)));\n"
        f"{record} {{ {fields} }};\n{declaration};",
        f'_Static_assert(sizeof({record}) == 32 && _Alignof({record}) == 32, "fixed layout");\n'
        f"{declaration} {{ {body} }}\n"
        f"int witness(void) {{ return {29 if changed else 17}; }}",
        client=(
            "int main(void) {\n"
            '    if (!__builtin_cpu_supports("avx")) return witness();\n'
            "    union Packet data = { .code = 17 }; return entry(data);\n"
            "}\n"
            if mixed_union
            else "int main(void) { return witness(); }\n"
        ),
        ir_check=("entry", pattern, True),
    )


def _variadic_overflow(width: int) -> Probe:
    lanes = width // 4
    isa = "avx" if width == 32 else "avx512f"
    # Six fixed INTEGER parameters and a MEMORY-class record precede the tail.
    # The first variadic long is at stack offset 24, then the vector and the
    # last long at twice the vector width.
    parameters = (
        "long a, long b, long c, long d, long e, long f, struct Spread spread, ..."
    )
    prototype = f"int consume({parameters})"
    return Probe(
        f"typedef float Wide __attribute__((vector_size({width})));\n"
        "struct Spread { long data[3]; };\n"
        f"{prototype};\n"
        "int entry(const Wide *input);",
        "#include <stdarg.h>\n"
        f"{prototype} {{\n"
        "    va_list rest; va_start(rest, spread);\n"
        "    long head = va_arg(rest, long);\n"
        "    Wide vector = va_arg(rest, Wide);\n"
        "    long tail = va_arg(rest, long); va_end(rest);\n"
        f"    return (int)(spread.data[2] + head + vector[{lanes - 1}] + tail);\n"
        "}\n"
        "int entry(const Wide *input) {\n"
        "    return consume(0, 0, 0, 0, 0, 0, (struct Spread){{0, 0, 2}}, 3L, *input, 5L);\n"
        "}\n"
        "int witness(void) { return 17; }",
        client=(
            "int main(void) {\n"
            f'    if (!__builtin_cpu_supports("{isa}")) return witness();\n'
            f"    Wide vector = {{0}}; vector[{lanes - 1}] = 7.0f; return entry(&vector);\n"
            "}\n"
        ),
        ir_check=(
            "consume",
            rf"(?s)(?P<aligned>%\d+) = call ptr @llvm[.]ptrmask[.]p0[.]i64\(ptr %\d+, i64 -{width}\)"
            rf".*?getelementptr i8, ptr (?P=aligned), i32 {width}"
            rf".*?load <{lanes} x float>, ptr (?P=aligned), align {width}",
            True,
        ),
        asm_check=(
            rf"(?s)\A(?=.*andq\s+[$]-{width},\s*%rsp)"
            r"(?=.*movq\s+[$]3,\s*24\(%(?P<stack>rsp|rax)\))"
            rf"(?=.*movq\s+[$]5,\s*{width * 2}\(%(?P=stack)\))"
            r"(?=.*(?:movb\s+[$]0,\s*%al|xorl\s+%eax,\s*%eax).*?callq\s+consume\b)"
        ),
    )


def _clang_target_vector(family: str, changed: bool, control: bool) -> Probe:
    wide64 = family == "avx512_vector_target_return"
    fixed_parameter = family == "avx_vector_target_parameter"
    aggregate = family in {
        "avx_vector_target_aggregate_return",
        "avx_vector_target_aggregate_sret",
    }
    attr = "no-avx"
    if wide64:
        attr = "avx512f" if changed else "avx" if control else "avx,no-avx512f"
    elif changed or (control and (fixed_parameter or family.endswith("_sret"))):
        attr = "avx"
    elif control:
        attr = "sse2,no-avx"
    header = (
        f"typedef float Wide __attribute__((vector_size({64 if wide64 else 32})));\n"
        "#define ISA(flags) __attribute__((target(flags)))\n"
    )
    if aggregate:
        header += "struct Packet { Wide value; };\n"
    value_type = "struct Packet" if aggregate else "Wide"
    declaration = f"{value_type} entry(const {value_type} *value)"
    if fixed_parameter:
        declaration = "float entry(Wide value)"
    header += f'ISA("{attr}") {declaration};'
    body = (
        f"{declaration} {{ return {'value[7]' if fixed_parameter else '*value'}; }}\n"
        f"int witness(void) {{ return {29 if changed else 17}; }}"
    )
    if fixed_parameter:
        return Probe(
            header,
            body,
            ir_check=(
                "entry",
                r"^define [^\n]*@entry\([^\n]*\bbyval\(<8 x float>\)",
                True,
            ),
        )
    if family.endswith("_sret"):
        return Probe(
            header,
            body,
            ir_check=(
                "entry",
                r"^define [^\n]*@entry\([^\n]*\bsret\(%struct[.]Packet\)",
                True,
            ),
        )
    registers = (
        (r"%zmm0\b" if changed else r"%ymm1\b")
        if wide64
        else (r"%ymm0\b" if changed else r"%xmm1\b")
    )
    return Probe(header, body, asm_check=registers)


def _vector_float_prefix(family: str, changed: bool) -> Probe:
    args = "double _Complex a, double _Complex b, double _Complex c, "
    exhausted = family == "avx_vector_complex_exhausted"
    extended = family == "avx_vector_extended_prefix"
    if extended:
        args = "__float128 quad, long double _Complex wide, " + args
    else:
        args += ("double" if exhausted else "float") + " _Complex d, "
    decl = f"float entry({args}Wide value)"
    stack_offset = 48 if extended else 16
    return Probe(
        f"typedef float Wide __attribute__((vector_size(32)));\n{decl};",
        f"{decl} {{ return value[7]; }}\n"
        f"int witness(void) {{ return {29 if changed else 17}; }}",
        asm_check=(
            r"%ymm7\b" if changed else rf"(?s)\A(?!.*%ymm7\b).*?{stack_offset}\(%rbp\)"
        ),
    )
