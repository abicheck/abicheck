# SPDX-License-Identifier: Apache-2.0
"""Linux AMD64 C boundary cases with independent layout and call observations."""

from __future__ import annotations

from .c_abi_l2_probe import Probe

FINDINGS = {
    "narrow_bitfield_result": ("field_bitfield_changed", "Bits"),
    "c23_variadic_bitint_spill": ("typedef_base_changed", "Sample"),
    "complex_array_callback_packet": ("type_field_type_changed", "Packet"),
    "avx_vector_union_arrays": ("calling_convention_changed", "entry"),
    "c23_typeof_array_paths": ("func_params_changed", "entry"),
    "c23_typeof_callback_paths": ("func_params_changed", "entry"),
    "c23_typeof_qualified_path": ("type_field_type_changed", "Packet"),
    "vla_compound_stride": ("func_params_changed", "entry"),
    "gcc_atomic_odd_extents": ("type_field_offset_changed", "Packet"),
    "variadic_promoted_callback": ("func_params_changed", "entry"),
    "nested_vector_alignment": ("var_alignment_changed", "payload"),
}

OPTIONS = {
    "complex_array_callback_packet": {
        "control": ("-mlong-double-80",),
        "break": ("-mlong-double-128",),
    },
    "avx_vector_union_arrays": {"control": ("-mno-avx",), "break": ("-mavx",)},
}


def _bitfields(changed: bool, control: bool) -> Probe:
    base = "unsigned" if control else "unsigned int"
    fields = " ".join(f"{base} x{n}:{n if changed else n - 1};" for n in (8, 16, 32))
    return Probe(
        f"struct Bits {{ {fields} }};\n"
        "unsigned char low(struct Bits b);\nunsigned short high(struct Bits b);\n"
        "unsigned int entry(struct Bits b);",
        """unsigned char low(struct Bits b) { return b.x8; }
unsigned short high(struct Bits b) { return b.x16; }
unsigned int entry(struct Bits b) { return b.x32; }
int witness(void) {
    struct Bits b = {0};
    b.x8 = -1; b.x16 = -1; b.x32 = -1;
    if (low(b)==127 && high(b)==32767 && entry(b)==2147483647U) return 17;
    if (low(b)==255 && high(b)==65535 && entry(b)==4294967295U) return 29;
    return 97;
}""",
        additional_ir_checks=(
            ("high", r"zeroext i16 @high", True),
            ("entry", r"i32 @entry", True),
        ),
        ir_check=("low", r"zeroext i8 @low", True),
    )


def _bitint_spill(changed: bool, control: bool) -> Probe:
    width = 65 if changed else 64
    prefix = ", ".join(f"int i{i}, double f{i}" for i in range(6))
    args = "0, 0.0, " * 6
    decl = f"int entry({prefix}, double a, double b, Sample head, ...)"
    return Probe(
        f"typedef {'signed ' if control else ''}_BitInt({width}) Sample;\n{decl};",
        f"""#include <stdarg.h>
{decl} {{
    va_list ap;
    va_start(ap,head);
    Sample tail = va_arg(ap,Sample);
    double end = va_arg(ap,double);
    va_end(ap);
    if (head != 5 || tail != 13 || end != 7.) return 97;
    return sizeof(tail)==8 ? 17 : 29;
}}
int witness(void) {{ return entry({args}0., 0., (Sample)5, (Sample)13, 7.); }}""",
        ir_check=(
            "entry",
            r"byval\(i128\)" if changed else r"i64 noundef %\w+, \.\.\.",
            True,
        ),
    )


def _complex_packet(changed: bool) -> Probe:
    return Probe(
        """typedef long double _Complex Sample;
struct Packet { int tag; Sample values[2]; };
extern Sample (*handlers[2])(void);
int entry(struct Packet p);""",
        """static Sample read_value(void) { return 1.0L + 2.0Li; }
Sample (*handlers[2])(void) = {read_value, read_value};
_Static_assert(sizeof(struct Packet)==80 && _Alignof(struct Packet)==16,"layout");
int entry(struct Packet p) { return p.tag + (__real__ p.values[1] == 1.0L); }
int witness(void) {
    struct Packet p = {16, {0, handlers[1]()}};
    const unsigned char *v = (const unsigned char *)&p.values[1];
    if (entry(p)!=17) return 97;
    return v[7] == 0x80 && v[8] == 0xff && v[9] == 0x3f ? 17 : 29;
}""",
        ir_check=(
            "entry",
            r"fcmp oeq fp128" if changed else r"fcmp oeq x86_fp80",
            True,
        ),
    )


def _union_arrays(changed: bool) -> Probe:
    return Probe(
        """typedef float Wide __attribute__((vector_size(32)));
union Overlay { Wide value; int words[8]; double pairs[4]; };
int entry(union Overlay data);
__attribute__((ms_abi)) int indirect(union Overlay data);
__attribute__((ms_abi)) union Overlay hidden(void);""",
        """int entry(union Overlay data) { return data.words[0]; }
__attribute__((ms_abi)) int indirect(union Overlay data) { return data.words[0]; }
__attribute__((ms_abi)) union Overlay hidden(void) { return (union Overlay){0}; }
int witness(void) {
#ifdef __AVX__
    return 29;
#else
    return 17;
#endif
}""",
        additional_ir_checks=(
            ("indirect", r"win64cc i32 @indirect\(ptr [^,]*%\w+\)", True),
            ("hidden", r"win64cc void @hidden\(ptr .*sret\(%union.Overlay\)", True),
        ),
        ir_check=(
            "entry",
            r"@entry\(<4 x double>" if changed else r"byval\(%union.Overlay\)",
            True,
        ),
    )


def _paths(family: str, changed: bool, control: bool) -> Probe:
    callback = family.endswith("callback_paths")
    if callback:
        arg = "long" if changed else "int"
        field = f"int (*item)({arg})"
        direct = "int (*{name})(int)"
        measure = "return __builtin_types_compatible_p(typeof(payload),int (*)(int)) ? 17 : 29;"
    else:
        count = 5 if changed else 4
        field = f"int item[{count}]"
        direct = "int (*{name})[4]"
        measure = "return sizeof(*payload)==16 ? 17 : 29;"
    operator = "" if callback else "&"
    spelling = (
        direct if control else f"typeof({operator}((struct Hidden *)0)->item) {{name}}"
    )
    param = spelling.format(name="value")
    obj = spelling.format(name="payload")
    member = spelling.format(name="nested")
    return Probe(
        f"struct Hidden {{ {field}; }};\nstruct Packet {{ {member}; }};\n"
        f"extern {obj};\nextern struct Packet table;\nint entry({param});",
        f"{obj};\nstruct Packet table;\nint entry({param}) {{ "
        + ("return value(-1);" if callback else "return sizeof(*value);")
        + f" }}\nint witness(void) {{ {measure} }}",
        ir_check=(
            "entry",
            r"call i32 %\w+\(i64" if callback else r"ret i32 20",
            changed,
        ),
    )


def _qualified_path(changed: bool, control: bool) -> Probe:
    base = "long" if changed else "int"
    spelling = (
        "const volatile int" if control else "typeof(((struct Hidden *)0)->leaf.value)"
    )
    return Probe(
        f"struct Hidden {{ struct {{ const volatile {base} value; }} leaf; }};\n"
        f"struct Packet {{ {spelling} *const *item; }};\nint entry(struct Packet *p);",
        "int entry(struct Packet *p) { return sizeof(**p->item); }\n"
        "int witness(void) { return entry(0)==4 ? 17 : 29; }",
        ir_check=("entry", r"ret i32 8", changed),
    )


def _stride(changed: bool, control: bool) -> Probe:
    bound = "(n + 1) * m" if changed else "(n * m) + 1" if control else "n * m + 1"
    decl = f"int entry(int n, int m, const int (*matrix)[{bound}])"
    return Probe(
        decl + ";",
        decl + " { return sizeof(*matrix)/sizeof(int); }",
        client="int main(void) { int n=entry(2,3,0); return n==7 ? 17 : n==9 ? 29 : 97; }",
        ir_check=("entry", r"(?s)mul nsw i32.*add nsw i32", not changed),
        witness_declaration="",
    )


def _atomic(changed: bool, control: bool) -> Probe:
    # GCC keeps odd-sized byte records at their exact extent. Check the
    # layout in the producer before making any assumptions about the scan.
    sizes = (3, 5, 7, 9, 15, 17)
    header = "".join(
        f"typedef struct Cell{n} {{ char data[{n}]; }} Cell{n};\n" for n in sizes
    )
    fields = " ".join(
        f"_Atomic({'struct ' if control else ''}Cell{n}) x{n};" for n in sizes
    )
    align = "_Alignas(8) " if changed else ""
    header += f"struct Packet {{ _Alignas(64) char tag; {align}{fields} }};\nint entry(const struct Packet *p);"
    assertions = "".join(
        f'_Static_assert(sizeof(_Atomic(Cell{n}))=={n} && _Alignof(_Atomic(Cell{n}))==1, "atomic extent");\n'
        for n in sizes
    )
    assertions += f'_Static_assert(sizeof(struct Packet)==64 && __builtin_offsetof(struct Packet,x3)=={8 if changed else 1},"offset");\n'
    return Probe(
        header,
        assertions
        + "int entry(const struct Packet *p) { return ((const unsigned char*)p)[__builtin_offsetof(struct Packet,x3)]; }",
        client="int main(void) { struct Packet p={0}; unsigned char *v=(unsigned char*)&p; v[1]=17; v[8]=29; return entry(&p); }",
        witness_declaration="",
    )


def _callback(changed: bool, control: bool) -> Probe:
    # A K&R caller compiled separately promotes float to double. The
    # new prototype passes float directly. Observe it through a safe shim.
    proto = "int (*cb)(float)" if changed else "int (*cb)()"

    tag = "signed int" if control else "int"
    return Probe(
        f"int entry({proto}, {tag} tag, ...);\nint handle({'float' if changed else ''});",
        f"""#include <stdarg.h>
int entry({proto}, int tag, ...) {{
    va_list ap;
    va_start(ap,tag);
    double v=va_arg(ap,double);
    va_end(ap);
    return cb((float)v) + tag;
}}
int witness(void) {{
    if (entry(handle,0,17.0f)!=17) return 97;
    return __builtin_types_compatible_p(__typeof__(&handle),int (*)(double)) ? 17 : 29;
}}""",
        flags=("callback.c",),
        ir_check=(
            "entry",
            r"call i32 [^\n]*%\w+\(float\b"
            if changed
            else r"call i32 [^\n]*%\w+\(double\b",
            True,
        ),
    )


def _alignment(changed: bool, control: bool) -> Probe:
    align = 32 if changed else 64
    spec = f"__attribute__((aligned({align})))" if control else f"_Alignas({align})"
    decl = f"{spec} Wide payload[2][3]"
    item = f"{spec} Wide item"
    return Probe(
        f"typedef float Wide __attribute__((vector_size(32)));\nextern {decl};\nextern {item};",
        f"{decl};\n{item};\n"
        '_Static_assert(sizeof(payload)==192 && sizeof(item)==32,"fixed sizes");\n'
        "int witness(void) { return __alignof__(payload)==64 && __alignof__(item)==64 ? 17 : 29; }",
    )


def boundary(family: str, changed: bool, control: bool) -> Probe:
    if family == "narrow_bitfield_result":
        return _bitfields(changed, control)
    if family == "c23_variadic_bitint_spill":
        return _bitint_spill(changed, control)
    if family == "complex_array_callback_packet":
        return _complex_packet(changed)
    if family == "avx_vector_union_arrays":
        return _union_arrays(changed)
    if family in {"c23_typeof_callback_paths", "c23_typeof_array_paths"}:
        return _paths(family, changed, control)
    if family == "c23_typeof_qualified_path":
        return _qualified_path(changed, control)
    if family == "vla_compound_stride":
        return _stride(changed, control)
    if family == "gcc_atomic_odd_extents":
        return _atomic(changed, control)
    if family == "variadic_promoted_callback":
        return _callback(changed, control)
    if family == "nested_vector_alignment":
        return _alignment(changed, control)
    raise KeyError(family)
