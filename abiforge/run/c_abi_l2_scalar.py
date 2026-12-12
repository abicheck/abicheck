# SPDX-License-Identifier: Apache-2.0
"""Compiler-lowering and runtime witnesses for C scalar types."""

from __future__ import annotations

from .c_abi_l2_probe import Probe


def scalar_fixture(
    family: str, changed: bool, control: bool, stable: str
) -> Probe | None:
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
