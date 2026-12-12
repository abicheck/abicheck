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
    return None
