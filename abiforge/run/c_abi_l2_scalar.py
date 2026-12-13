# SPDX-License-Identifier: Apache-2.0
"""Compiler-lowering and runtime witnesses for C scalar types."""

from __future__ import annotations

from .c_abi_l2_probe import Probe, frozen_register_client


def scalar_fixture(
    family: str, changed: bool, control: bool, stable: str
) -> Probe | None:
    if family in {"gcc_long_double_real_format", "gcc_long_double_complex_format"}:
        complex = family == "gcc_long_double_complex_format"
        return _gcc_long_double_format(complex, changed)
    if family == "gcc_long_double_array_format":
        return _gcc_long_double_array(changed)
    if family == "variadic_overaligned_forwarding":
        return _variadic_overaligned_forwarding(changed, control)
    if family in {
        "c23_variadic_bit_int",
        "c23_variadic_bitfield",
        "c23_variadic_half",
        "c23_variadic_long_double",
    }:
        return _variadic_promotions(family, changed, control)
    if family.startswith("integer_argument_width_"):
        return _integer_argument_width(int(family.rsplit("_", 1)[-1]), changed, control)
    if family in {"bit_precise_mixed_record", "bit_precise_union_boundary"}:
        return _mixed_bit_precise(family, changed, control)
    scalar_returns = {
        "scalar_return": ("int", "long long", 4, r"\bi64 @entry\("),
        "scalar_complex": (
            "float _Complex",
            "double _Complex",
            8,
            r"^define [^\n]*\bdouble\b",
        ),
        "long_double": (
            "double",
            "long double",
            8,
            r"^define [^\n]*\bx86_fp80 @entry",
        ),
        "bit_precise": (
            "_BitInt(15)",
            "_BitInt(40)",
            2,
            r"^define [^\n]*\bi(?:40|64) @entry",
        ),
    }
    if family in scalar_returns:
        old_type, new_type, old_size, ir_pattern = scalar_returns[family]
        result = new_type if changed else old_type
        return Probe(
            f"{result} entry(void);",
            f"{result} entry(void) {{ return 0; }}\n"
            f"int witness(void) {{ return sizeof(entry()) > {old_size} ? 29 : {stable}; }}",
            ir_check=("entry", ir_pattern, changed),
        )
    if family == "half_precision_return":
        spelling = (
            "unsigned short"
            if changed
            else "__typeof__(_Float16)"
            if control
            else "_Float16"
        )
        lowering = r"\bzeroext i16 @entry\(" if changed else r"\bhalf @entry\("
        return Probe(
            f"{spelling} entry(void);",
            f'_Static_assert(sizeof({spelling}) == 2, "fixed scalar size");\n'
            f"{spelling} entry(void) {{ return 1; }}\n"
            "int witness(void) { return 17; }",
            client=frozen_register_client(
                ("pxor %xmm0, %xmm0",),
                (
                    "movd %xmm0, %ecx",
                    "movl $29, %eax",
                    "cmpw $0x3c00, %cx",
                    "jne 1f",
                    "movl $17, %eax",
                    "1:",
                ),
            ),
            ir_check=("entry", lowering, True),
        )
    if family in {"signed_short_argument", "signed_short_return"}:
        returning = family.endswith("_return")
        spelling = (
            "unsigned short" if changed else "short int" if control else "signed short"
        )
        extension = "zeroext" if changed else "signext"
        if returning:
            return Probe(
                f"{spelling} entry(void);",
                f"{spelling} entry(void) {{ return ({spelling})-1; }}\n"
                "int witness(void) { return entry() < 0 ? 17 : 29; }",
                ir_check=("entry", rf"^define [^\n]*{extension} i16 @entry", True),
            )
        return Probe(
            f"int entry({spelling});",
            f"int entry({spelling} value) {{ return value < 0 ? 17 : 29; }}\n"
            "int witness(void) { return 17; }",
            client="int main(void) { return entry(-1); }",
            ir_check=("entry", rf"^define [^\n]*@entry\(i16[^\n]*{extension}", True),
        )
    if family == "c23_bool_return":
        spelling = "unsigned char" if changed else "bool" if control else "_Bool"
        width = 8 if changed else 1
        return Probe(
            f"{spelling} entry(void);",
            f"{spelling} entry(void) {{ return {2 if changed else 1}; }}\n"
            "int witness(void) { return 17; }",
            client="int main(void) { return entry() ? 17 : 29; }",
            ir_check=("entry", rf"^define [^\n]*zeroext i{width} @entry", True),
        )
    if family == "c23_variadic_promotions":
        base = "long long" if changed else "short int" if control else "short"
        promoted = "long long" if changed else "int"
        width = 64 if changed else 32
        forward = "enum Marker marker = NEG; return entry(&marker, marker, 2.25f);"
        return Probe(
            f"enum Marker : {base} {{ NEG = -1 }};\n"
            "int entry(const enum Marker *anchor, ...);",
            "#include <stdarg.h>\n"
            "int entry(const enum Marker *anchor, ...) {\n"
            "    va_list ap; va_start(ap, anchor);\n"
            f"    {promoted} marker = va_arg(ap, {promoted});\n"
            "    double value = va_arg(ap, double); va_end(ap);\n"
            "    return marker == -1 && value == 2.25 ? 17 : 29;\n"
            "}\n"
            f"int witness(void) {{ {forward} }}",
            client=f"int main(void) {{ {forward} }}",
            ir_check=(
                "witness",
                rf"@entry\(ptr noundef %\d+, i{width} noundef %\d+, double noundef 2[.]250000e[+]00\)",
                True,
            ),
        )
    if family.startswith("gcc_decimal"):
        size = int(family.removeprefix("gcc_decimal")) // 8
        decimal = f"_Decimal{8 * size}"
        binary = {4: "float", 8: "double", 16: "__float128"}[size]
        spelling = (
            binary if changed else f"__typeof__({decimal})" if control else decimal
        )
        return Probe(
            f"typedef {spelling} Amount;\nAmount entry(Amount);",
            f'_Static_assert(sizeof(Amount) == {size} && _Alignof(Amount) == {size}, "format layout");\n'
            "Amount entry(Amount value) { (void)value; return (Amount)17; }\n"
            "int witness(void) { return 17; }",
            client=(
                "#include <string.h>\n"
                "int main(void) {\n"
                "    Amount actual = entry((Amount)16), expected = 17;\n"
                "    return memcmp(&actual, &expected, sizeof actual) == 0 ? 17 : 29;\n"
                "}\n"
            ),
        )
    if family == "bit_precise_eightbytes":
        width = "129" if changed else "64 + 1" if control else "65"
        ir = (
            r"^define [^\n]*void @entry\([^\n]*\bsret\([^\n]*\bbyval\("
            if changed
            else r"^define [^\n]*\{ i64, i64 \} @entry\(i64[^\n]*, i64"
        )
        return Probe(
            f"typedef unsigned _BitInt({width}) Wide;\nWide entry(Wide);",
            "Wide entry(Wide value) { return value + 1; }\n"
            "int witness(void) { return sizeof(Wide) == 16 ? 17 : 29; }",
            ir_check=("entry", ir, True),
        )
    if family == "bit_precise_integer_boundary":
        width = "65" if changed else "8 * 8" if control else "64"
        ir = (
            r"^define [^\n]*\{ i64, i64 \} @entry\(i64[^\n]*, i64"
            if changed
            else r"^define [^\n]*\bi64 @entry\(i64[^,)]*\)"
        )
        return Probe(
            f"typedef unsigned _BitInt({width}) Wide;\nWide entry(Wide);",
            "Wide entry(Wide value) { return value + 1; }\n"
            "int witness(void) { return sizeof(Wide) == 8 ? 17 : 29; }",
            ir_check=("entry", ir, True),
        )
    if family == "bit_precise_same_storage":
        width = "65" if changed else "128 - 1" if control else "127"
        ir_width = 65 if changed else 127
        return Probe(
            f"typedef signed _BitInt({width}) Wide;\nint entry(Wide);",
            '_Static_assert(sizeof(Wide) == 16 && _Alignof(Wide) == 8, "Wide layout");\n'
            "int entry(Wide value) { return value < 0 ? 29 : 17; }\n"
            "int witness(void) { return 17; }",
            client="int main(void) { return entry((Wide)1 << 64); }\n",
            ir_check=("entry", rf"\bicmp slt i{ir_width}\b", True),
        )
    if family == "float128_typedef":
        target = "__float128" if changed else "long double"
        ir_type = "fp128" if changed else "x86_fp80"
        return Probe(
            f"typedef {target} Real;\nReal entry(Real value);",
            '_Static_assert(sizeof(Real) == 16 && _Alignof(Real) == 16, "Real layout");\n'
            "Real entry(Real value) { return value; }\n"
            f"int witness(void) {{ return {29 if changed else stable}; }}",
            ir_check=("entry", rf"^define [^\n]*\b{ir_type} @entry\({ir_type}", True),
        )
    if family in {"long_double_option", "long_double_binary128_option"}:
        alias = family == "long_double_binary128_option"
        decl = (
            "Real entry(Real value)"
            if alias
            else "long double entry(long double value)"
        )
        prefix = "typedef long double Real;\n" if alias else ""
        ir_type = "x86_fp80"
        if changed:
            ir_type = "double" if family == "long_double_option" else "fp128"
        return Probe(
            f"{prefix}{decl};",
            f"{decl} {{ return value; }}\n"
            "int witness(void) { return __LDBL_MANT_DIG__ == 64 ? 17 : 29; }",
            ir_check=("entry", rf"^define [^\n]*\b{ir_type} @entry\({ir_type}", True),
        )
    if family in {"complex_long_double_option", "complex_long_double_binary128_option"}:
        binary128 = family == "complex_long_double_binary128_option"
        prefix = "typedef long double _Complex Complex;\n" if binary128 else ""
        ctype = "Complex" if binary128 else "long double _Complex"
        size, align = (16, 8) if changed and not binary128 else (32, 16)
        if not changed:
            lowering = r"^define [^\n]*\{ x86_fp80, x86_fp80 \} @entry\([^\n]*\bbyval\("
        elif binary128:
            lowering = r"^define [^\n]*void @entry\([^\n]*\bsret\(\{ fp128, fp128 \}\)[^\n]*\bbyval\("
        else:
            lowering = r"^define [^\n]*\{ double, double \} @entry\(double[^,]*, double"
        decl = f"{ctype} entry({ctype} value)"
        return Probe(
            f"{prefix}{decl};",
            f'_Static_assert(sizeof({ctype}) == {size} && _Alignof({ctype}) == {align}, "complex layout");\n'
            f"{decl} {{ return value + 1; }}\n"
            "int witness(void) { return __real__ entry(16 + 2.0Li) == 17"
            " && __imag__ entry(16 + 2.0Li) == 2"
            " && __LDBL_MANT_DIG__ == 64 ? 17 : 29; }",
            ir_check=("entry", lowering, True),
        )
    if family in {"long_double_object_format", "complex_long_double_field_format"}:
        return _floating_point_data(family)
    if family in {"long_double_pointer_format", "long_double_opaque_control"}:
        return _long_double_pointer(family, changed, control)
    if family == "complex_long_double_nested_format":
        return _complex_nested_long_double(changed)
    if family in {
        "long_double_array_format",
        "long_double_callback_format",
        "long_double_aggregate_argument",
        "long_double_aggregate_return",
    }:
        return _nested_long_double(family, changed)
    if family in {"plain_char_array_option", "explicit_char_array_option"}:
        ctype = "char" if family == "plain_char_array_option" else "signed char"
        return Probe(
            f"typedef {ctype} Cell;\n"
            "typedef Cell Storage[2][3];\n"
            "struct Packet { Storage bytes; };\n"
            "extern Storage table;\n"
            "int entry(const struct Packet *p);",
            "Storage table;\n"
            "int entry(const struct Packet *p) {\n"
            "  int values = p->bytes[1][2] + table[1][2];\n"
            "  return values < 0 ? 17 : 29;\n"
            "}\n"
            "int witness(void) { return 17; }",
            "#include <string.h>\n"
            "int main(void) {\n"
            "  struct Packet p;\n"
            "  memset(p.bytes, 255, sizeof p.bytes);\n"
            "  memset(table, 255, sizeof table);\n"
            "  return entry(&p);\n"
            "}\n",
            ir_check=("entry", r"\bzext i8 .* to i32", changed),
        )
    if family == "plain_char_callback_array_option":
        return Probe(
            "typedef char Cell;\n"
            "typedef Cell (*Leaf)(Cell);\n"
            "typedef int (*Forward)(Leaf);\n"
            "struct Packet { Forward slots[2]; };\n"
            "extern struct Packet packet;",
            "static Cell echo(Cell value) { return value; }\n"
            "static int relay(Leaf leaf) { return leaf((Cell)0xff) < 0 ? 17 : 29; }\n"
            "struct Packet packet = { { relay, relay } };\n"
            "int witness(void) { return packet.slots[1](echo); }",
            ir_check=("relay", r"call zeroext i8", changed),
        )
    if family == "plain_char_inline_callback_result":
        return Probe(
            "extern int (*(*factory)(void))(char);",
            "static int leaf(char value) { return value < 0 ? 17 : 29; }\n"
            "static int (*produce(void))(char) { return leaf; }\n"
            "int (*(*factory)(void))(char) = produce;\n"
            "int witness(void) { return factory()((char)255); }",
            ir_check=("witness", r"call i32 %[^\s(]+\(i8 noundef zeroext", changed),
        )
    if family == "plain_char_callback_option":
        return Probe(
            "typedef char Cell;\n"
            "typedef Cell (*Hook)(Cell);\n"
            "extern Hook hook;\n"
            "Hook entry(void);",
            "static Cell echo(Cell value) { return value; }\n"
            "Hook hook = echo;\n"
            "Hook entry(void) { return echo; }\n"
            "int witness(void) { return hook((Cell)0xff) < 0 ? 17 : 29; }",
            ir_check=("witness", r"call zeroext i8", changed),
        )
    return None


def _gcc_long_double_format(complex: bool, changed: bool) -> Probe:
    scalar = "_Complex long double" if complex else "long double"
    size = 32 if complex else 16
    if changed:
        assembly = r"\bmovq\s+%rdi," if complex else r"\bmovaps\s+%xmm0,"
    else:
        assembly = r"\bfldt\s+16\(%rbp\)"
    return Probe(
        f"extern {scalar} payload;\n{scalar} entry({scalar} value);",
        f'_Static_assert(sizeof(payload) == {size} && _Alignof({scalar}) == 16, "fixed format layout");\n'
        f"{scalar} payload = 1.0L;\n"
        f"{scalar} entry({scalar} value) {{ return value; }}\n"
        "int witness(void) { return 17; }",
        client=(
            "#include <string.h>\n"
            "int main(void) {\n"
            "    static const long double expected = 1.0L;\n"
            "    return memcmp(&expected, &payload, 10) == 0 ? 17 : 29;\n"
            "}\n"
        ),
        asm_check=assembly,
    )


def _gcc_long_double_array(changed: bool) -> Probe:
    return Probe(
        "typedef long double Sample;\nextern Sample payload[2];\nint entry(void);",
        '_Static_assert(sizeof(payload) == 32, "fixed array extent");\n'
        "Sample payload[2] = {1.0L, 2.0L};\n"
        "int entry(void) { return payload[0] == 1.0L ? 17 : 29; }\n"
        "int witness(void) { return entry(); }",
        client=(
            "#include <string.h>\n"
            "int main(void) {\n"
            "    static const long double expected = 1.0L;\n"
            "    return memcmp(payload, &expected, 10) == 0 ? 17 : 29;\n"
            "}\n"
        ),
        asm_check=r"\bcall[^\n]*__eqtf2" if changed else r"\bfldt[^\n]*\(",
    )


def _variadic_overaligned_forwarding(changed: bool, control: bool) -> Probe:
    align = 64 if changed else 32
    record = (
        "struct Parcel { _Alignas(32) unsigned long words[8]; };"
        if control
        else f"struct __attribute__((aligned({align}))) Parcel {{ unsigned long words[8]; }};"
    )
    signature = "int entry(const struct Parcel *anchor, long b, long c, long d, long e, long f, ...)"
    return Probe(
        f"{record}\n{signature};",
        r"""
#include <stdarg.h>
#include <stdint.h>
#include <string.h>

_Static_assert(sizeof(struct Parcel) == 64, "fixed record extent");

static uintptr_t stack_cursor(va_list *values) {
    uintptr_t cursor;
    memcpy(&cursor, (const unsigned char *)*values + 8, sizeof(cursor));
    return cursor;
}

static int consume(va_list *copy) {
    long lead = va_arg(*copy, long);
    uintptr_t before = stack_cursor(copy);
    struct Parcel payload = va_arg(*copy, struct Parcel);
    uintptr_t after = stack_cursor(copy);
    long tail = va_arg(*copy, long);
    size_t align = _Alignof(struct Parcel);
    uintptr_t aligned = (before + align - 1) & ~(align - 1);
    if (after != aligned + sizeof(payload) ||
        lead != 11 || payload.words[0] != 17 || tail != 23)
        return 99;
    return align == 32 ? 17 : 29;
}
"""
        + f"""
{signature} {{
    va_list values, copy;
    va_start(values, f);
    va_copy(copy, values);
    int observed = consume(&copy);
    va_end(copy);
    va_end(values);
    return observed;
}}

int witness(void) {{
    struct Parcel parcel = {{{{17}}}};
    return entry(&parcel, 0, 0, 0, 0, 0, 11L, parcel, 23L);
}}
""",
        ir_check=("witness", rf"\bbyval\(%struct.Parcel\) align {align}\b", True),
    )


def _variadic_promotions(family: str, changed: bool, control: bool) -> Probe:
    if family == "c23_variadic_bitfield":
        field = (
            "unsigned long long value : 48"
            if changed
            else f"{'unsigned' if control else 'unsigned int'} value : 3"
        )
        types = f"struct __attribute__((aligned(8))) Sample {{ {field}; }};"
        sample = "struct Sample"
        promoted = "unsigned long long" if changed else "int"
        expression = "((struct Sample){3}).value"
        observed = 3
        lowering = r"i64 noundef 3" if changed else r"i32 noundef 3"
    else:
        sample, promoted, expression, observed = "Sample", "Sample", "(Sample)17", 17
        if family == "c23_variadic_bit_int":
            width = "129" if changed else "64 + 1" if control else "65"
            types = f"typedef signed _BitInt({width}) Sample;"
            lowering = (
                r"ptr noundef byval\(\[24 x i8\]\) align 8 [^,]+"
                if changed
                else r"i64 noundef [^,]+, i64 noundef [^,]+"
            )
        else:
            replacement = "_Float16" if family == "c23_variadic_half" else "long double"
            spelling = (
                replacement if changed else "typeof(float)" if control else "float"
            )
            types = f"typedef {spelling} Sample;"
            if changed:
                lowering = (
                    r"half noundef [^,]+"
                    if family == "c23_variadic_half"
                    else r"x86_fp80 noundef [^,]+"
                )
            else:
                promoted = "double"
                lowering = r"double noundef [^,]+"
    signature = f"int entry(const {sample} *anchor, ...)"
    result = 29 if changed else 17
    return Probe(
        f"{types}\n{signature};",
        f"""\
#include <stdarg.h>
{signature} {{
    va_list values;
    va_start(values, anchor);
    {promoted} value = va_arg(values, {promoted});
    int sentinel = va_arg(values, int);
    va_end(values);
    return value == {observed} && sentinel == 23 ? {result} : 98;
}}
int witness(void) {{ return entry(0, {expression}, 23); }}
""",
        ir_check=("witness", rf"@entry\(ptr [^,]+, {lowering}, i32 noundef 23\)", True),
    )


def _integer_argument_width(width: int, changed: bool, control: bool) -> Probe:
    forms = {
        8: ("signed char", "char signed"),
        16: ("short", "signed short int"),
        32: ("int", "signed int"),
        64: ("long", "long int"),
    }
    effective_width = width * 2 if changed else width
    declared_type = forms[effective_width][int(control)]
    declaration = f"int entry({declared_type} value)"
    return Probe(
        declaration + ";",
        declaration + " { return value < 0 ? 17 : 29; }\n",
        client=frozen_register_client((f"movabsq $0x{(1 << width) - 1:x}, %rdi",), ()),
        ir_check=("entry", rf"^define [^\n]*@entry\(i{effective_width}\b", True),
        witness_declaration="",
    )


def _mixed_bit_precise(family: str, changed: bool, control: bool) -> Probe:
    union = family == "bit_precise_union_boundary"
    before, after = (64, 65) if union else (24, 32)
    type_width = after if changed else before
    width = f"{before - 1} + 1" if control else str(type_width)
    tag = "union Packet" if union else "struct Packet"
    other_fields = (
        "unsigned char bytes[16];" if union else "float sample; long sentinel;"
    )
    declaration = f"int entry({tag} packet)"
    sentinel_check = "" if union else "    if (packet.sentinel != 23) return 99;\n"
    ir_pattern = (
        r"\bsext i24\b" if not union and not changed else rf"\bicmp slt i{type_width}\b"
    )
    return Probe(
        f"{tag} {{ signed _BitInt({width}) value; {other_fields} }};\n{declaration};",
        f'_Static_assert(sizeof({tag}) == 16 && _Alignof({tag}) == 8, "fixed layout");\n'
        f"{declaration} {{\n"
        f"{sentinel_check}"
        "    return packet.value < 0 ? 17 : 29;\n"
        "}",
        client=frozen_register_client(
            (
                f"movabsq $0x{(1 << before) - 1:x}, %rdi",
                f"movq ${0 if union else 23}, %rsi",
            ),
            (),
        ),
        ir_check=("entry", ir_pattern, True),
        witness_declaration="",
    )


def _floating_point_data(family: str) -> Probe:
    if family == "long_double_object_format":
        header = "typedef long double Real;\nextern Real value;"
        body = (
            '_Static_assert(sizeof(Real) == 16 && _Alignof(Real) == 16, "real layout");\n'
            "Real value = 1.0L;"
        )
        address = "&value"
    else:
        header = (
            "struct Payload { int tag; _Complex long double sample; };\n"
            "struct Packet { struct Payload inner; };\n"
            "const struct Packet *entry(void);"
        )
        body = (
            '_Static_assert(sizeof(struct Packet) == 48 && _Alignof(struct Packet) == 16, "record layout");\n'
            "static struct Packet value = {{17, 1.0L + 2.0Li}};\n"
            "const struct Packet *entry(void) { return &value; }"
        )
        address = "&entry()->inner.sample"
    # Compare the significant bytes of the consumer's x87 value. Reading
    # object bytes through character storage is defined for either provider.
    client = (
        "#include <string.h>\n"
        "static const long double expected = 1.0L;\n"
        f"int main(void) {{ return memcmp(&expected, {address}, 10) == 0 ? 17 : 29; }}\n"
    )
    return Probe(header, body + "\nint witness(void) { return 17; }", client)


def _nested_long_double(family: str, changed: bool) -> Probe:
    llvm_type = "fp128" if changed else "x86_fp80"
    if family == "long_double_array_format":
        return Probe(
            "typedef long double Element;\nextern Element payload[2];\nint entry(void);",
            '_Static_assert(sizeof(payload) == 32, "fixed array extent");\n'
            "Element payload[2];\n"
            "int entry(void) { return payload[0] == 1.0L ? 17 : 29; }\n"
            "int witness(void) { return 17; }",
            "#include <string.h>\n"
            "int main(void) {\n"
            "    static const long double expected = 1.0L;\n"
            "    memcpy(payload, &expected, sizeof(expected));\n"
            "    return entry();\n"
            "}\n",
            ir_check=("entry", rf"\bfcmp oeq {llvm_type}\b", True),
        )
    witness = (
        "int witness(void) {\n"
        "    static const long double expected = 1.0L;\n"
        "    const unsigned char *data = (const unsigned char *)&expected;\n"
        "    return data[7] == 0x80 && data[8] == 0xff && data[9] == 0x3f ? 17 : 29;\n"
        "}"
    )
    if family == "long_double_callback_format":
        return Probe(
            "extern long double (*callback)(void);",
            "static long double calculate(void) { return 1.0L; }\n"
            "long double (*callback)(void) = calculate;\n" + witness,
            ir_check=("calculate", rf"^define [^\n]*\b{llvm_type} @calculate\(", True),
        )
    if family == "long_double_aggregate_argument":
        declaration = "int entry(struct Packet packet)"
        body = "return packet.value == 1.0L;"
        pattern = (
            r"@entry\(fp128 "
            if changed
            else r"@entry\(ptr [^)]+byval\(%struct.Packet\)"
        )
    else:
        declaration = "struct Packet entry(void)"
        body = "return (struct Packet){1.0L};"
        pattern = rf"^define [^\n]*\b{llvm_type} @entry\("
    return Probe(
        f"struct Packet {{ long double value; }};\n{declaration};",
        '_Static_assert(sizeof(struct Packet) == 16 && _Alignof(struct Packet) == 16, "fixed aggregate layout");\n'
        f"{declaration} {{ {body} }}\n{witness}",
        ir_check=("entry", pattern, True),
    )


def _long_double_pointer(family: str, changed: bool, control: bool) -> Probe:
    if family == "long_double_opaque_control":
        llvm_type = "fp128" if control else "x86_fp80"
        return Probe(
            "struct Opaque;\n"
            "const struct Opaque *make_packet(void);\n"
            "int entry(const struct Opaque *);",
            "struct Opaque { long double value; };\n"
            "static const struct Opaque data = {1.0L};\n"
            "const struct Opaque *make_packet(void) { return &data; }\n"
            "int entry(const struct Opaque *p) { return p->value == 1.0L ? 17 : 29; }\n"
            "int witness(void) { return entry(make_packet()); }",
            client="int main(void) { return entry(make_packet()); }\n",
            ir_check=("entry", rf"\bfcmp oeq {llvm_type}\b", True),
        )
    llvm_type = "fp128" if changed else "x86_fp80"
    return Probe(
        "typedef long double Real;\n"
        "struct Packet { const Real *view; };\n"
        "extern const Real *exported;\n"
        "extern const Real (*rows)[2];\n"
        "int entry(const Real *value);\n"
        "const Real *get_pointer(void);\n"
        "const struct Packet *get_packet(void);",
        '_Static_assert(sizeof(Real) == 16 && _Alignof(Real) == 16, "fixed format extent");\n'
        "static const Real data[2] = {1.0L, 2.0L};\n"
        "static const struct Packet packet = {data};\n"
        "const Real *exported = data;\n"
        "const Real (*rows)[2] = &data;\n"
        "int entry(const Real *value) { return *value == 1.0L ? 17 : 29; }\n"
        "const Real *get_pointer(void) { return data; }\n"
        "const struct Packet *get_packet(void) { return &packet; }\n"
        "int witness(void) { return 17; }",
        client=(
            "#include <string.h>\n"
            "int main(void) {\n"
            "    static const Real expected = 1.0L;\n"
            "    int matches = (memcmp(exported, &expected, 10) == 0)"
            " + (memcmp(*rows, &expected, 10) == 0)"
            " + (memcmp(get_pointer(), &expected, 10) == 0)"
            " + (memcmp(get_packet()->view, &expected, 10) == 0);\n"
            "    int status = entry(&expected);\n"
            "    if (matches == 4 && status == 17) return 17;\n"
            "    if (matches == 0 && status == 29) return 29;\n"
            "    return 98;\n"
            "}\n"
        ),
        ir_check=("entry", rf"\bfcmp oeq {llvm_type}\b", True),
    )


def _complex_nested_long_double(changed: bool) -> Probe:
    lowering = (
        r"^define [^\n]*void @calculate\([^\n]*\bsret\("
        if changed
        else r"^define [^\n]*\{ x86_fp80, x86_fp80 \} @calculate\("
    )
    return Probe(
        "typedef _Complex long double Sample;\n"
        "extern Sample payload[2];\n"
        "extern Sample (*callback)(void);",
        '_Static_assert(sizeof(Sample) == 32 && _Alignof(Sample) == 16, "fixed complex extent");\n'
        "Sample payload[2] = {1.0L + 2.0Li};\n"
        "static Sample calculate(void) { return payload[0]; }\n"
        "Sample (*callback)(void) = calculate;\n"
        "int witness(void) { return 17; }",
        client=(
            "#include <string.h>\n"
            "int main(void) {\n"
            "    static const long double expected = 1.0L;\n"
            "    return memcmp(payload, &expected, 10) == 0 ? 17 : 29;\n"
            "}\n"
        ),
        ir_check=("calculate", lowering, True),
    )
