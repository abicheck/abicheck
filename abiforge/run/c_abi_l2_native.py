# SPDX-License-Identifier: Apache-2.0
"""Native C ABI witnesses for Linux x86-64."""

from __future__ import annotations

import subprocess
from pathlib import Path

from .c_abi_l2_aggregate_transport import (
    mixed_memory_return,
    sse_argument_bank,
    sse_return_bank,
    sse_spill_order,
)
from .c_abi_l2_bitfields import MS_BITFIELD_OPTIONS
from .c_abi_l2_boundaries import (
    FINDINGS as BOUNDARY_FINDINGS,
    OPTIONS as BOUNDARY_OPTIONS,
    boundary,
)
from .c_abi_l2_packed_vectors import OPTIONS as PACKED_VECTOR_OPTIONS, packed_vector
from .c_abi_l2_probe import Probe, frozen_register_client
from .c_abi_l2_scalar import scalar_fixture
from .c_abi_l2_vector import vector_fixture

NATIVE_FINDINGS: dict[str, tuple[str, str]] = {
    **BOUNDARY_FINDINGS,
    "scalar_return": ("func_return_changed", "entry"),
    "signed_short_argument": ("func_params_changed", "entry"),
    "signed_short_return": ("func_return_changed", "entry"),
    "c23_bool_return": ("func_return_changed", "entry"),
    "integer_argument_width_8": ("func_params_changed", "entry"),
    "integer_argument_width_16": ("func_params_changed", "entry"),
    "integer_argument_width_32": ("func_params_changed", "entry"),
    "c23_variadic_promotions": ("enum_underlying_size_changed", "Marker"),
    "c23_variadic_bit_int": ("typedef_base_changed", "Sample"),
    "c23_variadic_bitfield": ("type_field_type_changed", "Sample"),
    "c23_variadic_half": ("typedef_base_changed", "Sample"),
    "c23_variadic_long_double": ("typedef_base_changed", "Sample"),
    "scalar_complex": ("func_return_changed", "entry"),
    "half_precision_return": ("func_return_changed", "entry"),
    "long_double": ("func_return_changed", "entry"),
    "long_double_option": ("long_double_abi_changed", "entry"),
    "long_double_binary128_option": ("long_double_abi_changed", "entry"),
    "long_double_object_format": ("var_type_changed", "value"),
    "long_double_array_format": ("var_type_changed", "payload"),
    "long_double_callback_format": ("var_type_changed", "callback"),
    "long_double_pointer_format": ("long_double_abi_changed", "entry"),
    "long_double_aggregate_argument": ("type_field_type_changed", "Packet"),
    "long_double_aggregate_return": ("type_field_type_changed", "Packet"),
    "complex_long_double_field_format": ("type_field_type_changed", "Payload"),
    "complex_long_double_nested_format": ("var_type_changed", "payload"),
    "complex_long_double_option": ("long_double_abi_changed", "entry"),
    "complex_long_double_binary128_option": ("long_double_abi_changed", "entry"),
    "float128_typedef": ("typedef_base_changed", "Real"),
    "bit_precise": ("func_return_changed", "entry"),
    "bit_precise_eightbytes": ("typedef_base_changed", "Wide"),
    "bit_precise_integer_boundary": ("typedef_base_changed", "Wide"),
    "bit_precise_same_storage": ("typedef_base_changed", "Wide"),
    "bit_precise_mixed_record": ("type_field_type_changed", "Packet"),
    "bit_precise_union_boundary": ("union_field_type_changed", "Packet"),
    "vector": ("typedef_base_changed", "Vec"),
    **{
        family: ("calling_convention_changed", "entry")
        for family, options in PACKED_VECTOR_OPTIONS.items()
        if "break" in options
    },
    "avx_vector_parameter": ("calling_convention_changed", "entry"),
    "avx_vector_target_return": ("calling_convention_changed", "entry"),
    "avx512_vector_target_return": ("calling_convention_changed", "entry"),
    "avx_vector_target_aggregate_return": ("calling_convention_changed", "entry"),
    "avx_vector_after_x87": ("calling_convention_changed", "entry"),
    "avx_vector_complex_prefix": ("calling_convention_changed", "entry"),
    "avx_vector_extended_prefix": ("calling_convention_changed", "entry"),
    "avx_vector_ms_abi_parameter": ("calling_convention_changed", "entry"),
    "avx_vector_mixed_bank_rollback": ("calling_convention_changed", "entry"),
    "avx_vector_mixed_bank_sret": ("calling_convention_changed", "entry"),
    "avx_vector_named_variadic": ("calling_convention_changed", "entry"),
    "avx_vector_aggregate_parameter": ("calling_convention_changed", "entry"),
    "avx_vector_aggregate_return": ("calling_convention_changed", "entry"),
    "avx_vector_nested_aggregate_parameter": ("calling_convention_changed", "entry"),
    "avx_vector_nested_aggregate_return": ("calling_convention_changed", "entry"),
    "avx_vector_array_parameter": ("calling_convention_changed", "entry"),
    "avx_vector_array_return": ("calling_convention_changed", "entry"),
    "avx_vector_union_parameter": ("calling_convention_changed", "entry"),
    "avx_vector_union_return": ("calling_convention_changed", "entry"),
    "avx_mixed_union_result": ("calling_convention_changed", "entry"),
    "gcc_vector_target_option": ("calling_convention_changed", "entry"),
    "gcc_default_call_abi": ("calling_convention_changed", "entry"),
    "gcc_decimal32": ("typedef_base_changed", "Amount"),
    "gcc_decimal64": ("typedef_base_changed", "Amount"),
    "gcc_decimal128": ("typedef_base_changed", "Amount"),
    "gcc_long_double_real_format": ("long_double_abi_changed", "entry"),
    "gcc_long_double_complex_format": ("long_double_abi_changed", "entry"),
    "gcc_long_double_array_format": ("var_type_changed", "payload"),
    "avx_vector_last_register": ("calling_convention_changed", "entry"),
    "avx512_vector_return": ("calling_convention_changed", "entry"),
    "variadic": ("func_variadic_added", "entry"),
    "variadic_register_save": ("func_params_changed", "entry"),
    "variadic_overaligned_forwarding": ("type_alignment_changed", "Parcel"),
    "old_style_parameter": ("func_params_changed", "entry"),
    "trailing_parameter_call_preserved": ("func_params_changed", "entry"),
    "callback_parameter": ("func_params_changed", "entry"),
    "callback_return": ("func_return_changed", "entry"),
    "aggregate_argument": ("type_size_changed", "Packet"),
    "sse_spill_fp_first": ("type_alignment_changed", "Packet"),
    "sse_spill_fp_first_sret": ("type_alignment_changed", "Packet"),
    "sse_spill_int_first": ("type_alignment_changed", "Packet"),
    "sse_spill_int_first_sret": ("type_alignment_changed", "Packet"),
    "fixed_stack_overaligned": ("type_alignment_changed", "Packet"),
    "fixed_stack_overaligned_sret": ("type_alignment_changed", "Packet"),
    "transparent_union": ("calling_convention_changed", "entry"),
    "preserve_most_registers": ("calling_convention_changed", "entry"),
    "preserve_all_registers": ("calling_convention_changed", "entry"),
    "regcall_parameter": ("calling_convention_changed", "entry"),
    "aggregate_return": ("type_size_changed", "Packet"),
    "aggregate_argument_class": ("type_field_type_changed", "Packet"),
    "aggregate_mixed_memory_return": ("type_field_type_changed", "Packet"),
    "aggregate_sse_return_bank": ("type_field_type_changed", "Packet"),
    "aggregate_sse_argument_bank": ("type_field_type_changed", "Packet"),
    "aggregate_return_class": ("type_field_type_changed", "Packet"),
    "aggregate_register_exhaustion": ("type_field_type_changed", "Packet"),
    "packed": ("type_alignment_changed", "Packet"),
    "pack_struct_option": ("type_field_offset_changed", "Packet"),
    "ms_bitfield_option": ("type_field_offset_changed", "Packet"),
    "pack_enum_options": ("type_field_offset_changed", "Packet"),
    "zero_width_bit_field": ("type_field_offset_changed", "Packet"),
    "straddling_bit_field": ("type_field_offset_changed", "Packet"),
    "anonymous_aggregate": ("type_field_offset_changed", "Packet"),
    "nested_aggregate_alignment": ("type_field_offset_changed", "Packet"),
    "gcc_bitfield_signedness": ("type_field_type_changed", "Packet"),
    "vla_parameter": ("func_params_changed", "entry"),
    "vla_parameter_expression": ("func_params_changed", "entry"),
    "union": ("type_size_changed", "Packet"),
    "flexible_array": ("flexible_array_member_changed", "Packet"),
    "flexible_matrix": ("flexible_array_member_changed", "Packet"),
    "flexible_callback": ("flexible_array_member_changed", "Packet"),
    "renamed_flexible_callback": ("type_field_type_changed", "Packet"),
    "enum_width": ("enum_underlying_size_changed", "Packet"),
    "short_enums_option": ("enum_underlying_size_changed", "Mode"),
    "plain_char_parameter_option": ("char_signedness_changed", "<char>"),
    "plain_char_return_option": ("char_signedness_changed", "<char>"),
    "plain_char_alias_option": ("char_signedness_changed", "<char>"),
    "plain_char_object_option": ("char_signedness_changed", "<char>"),
    "plain_char_field_option": ("char_signedness_changed", "<char>"),
    "plain_char_array_option": ("char_signedness_changed", "<char>"),
    "plain_char_callback_option": ("char_signedness_changed", "<char>"),
    "plain_char_inline_callback_result": ("char_signedness_changed", "<char>"),
    "plain_char_callback_array_option": ("char_signedness_changed", "<char>"),
    "c23_fixed_enum": ("enum_underlying_size_changed", "Packet"),
    "c23_typeof_unqual": ("func_return_changed", "entry"),
    "c23_typeof_expression": ("func_return_changed", "entry"),
    "c23_typeof_unqual_expression": ("func_return_changed", "entry"),
    "c23_typeof_parameter": ("func_params_changed", "entry"),
    "c23_typeof_field": ("type_field_type_changed", "Packet"),
    "c23_typeof_object": ("var_type_changed", "payload"),
    "c23_typeof_nested_return": ("func_return_changed", "entry"),
    "c23_typeof_array_return": ("func_return_changed", "entry"),
    "c23_typeof_callback_result": ("func_return_changed", "entry"),
    "c23_typeof_nested_parameter": ("func_params_changed", "entry"),
    "c23_typeof_nested_object": ("var_type_changed", "payload"),
    "c23_typeof_typedef_chain": ("typedef_base_changed", "Element"),
    "atomic": ("atomic_qualifier_changed", "entry"),
    "atomic_record_field": ("type_field_offset_changed", "Bucket"),
    "atomic_scalar_array": ("type_field_offset_changed", "Packet"),
    "atomic_scalar_nested_array": ("type_field_offset_changed", "Matrix"),
    "gcc_atomic_aggregate_8": ("type_field_offset_changed", "Packet"),
    "atomic_aggregate_3": ("type_field_offset_changed", "Packet"),
    "atomic_aggregate_8": ("type_field_offset_changed", "Packet"),
    "atomic_aggregate_9": ("type_field_offset_changed", "Packet"),
    "array_object": ("var_type_changed", "payload"),
    "object_alignment": ("var_alignment_changed", "payload"),
    "array_parameter": ("func_params_changed", "entry"),
    "array_return": ("func_return_changed", "entry"),
    "tls": ("tls_var_size_changed", "payload"),
    "symbol_version": ("symbol_version_node_removed", "WITNESS_1"),
    "visibility": ("func_visibility_changed", "entry"),
    "ifunc": ("ifunc_introduced", "entry"),
    "weak_binding": ("symbol_binding_changed", "entry"),
}
NATIVE_COMPATIBLE = frozenset({"ifunc", "weak_binding"})
NATIVE_RISK = frozenset(
    {
        "plain_char_parameter_option",
        "plain_char_return_option",
        "plain_char_alias_option",
        "plain_char_object_option",
        "plain_char_field_option",
        "plain_char_array_option",
        "plain_char_callback_option",
        "plain_char_inline_callback_result",
        "plain_char_callback_array_option",
    }
)
NATIVE_EQUIVALENT = {
    "packed_ms_vector_record": ("control",),
    "long_double_opaque_control": ("control",),
    "gcc_explicit_sysv_call_abi": ("control",),
    "avx_vector_exhausted": ("control",),
    "transparent_union_equivalent": ("control",),
    "avx_vector_target_parameter": ("control",),
    "avx_vector_target_aggregate_sret": ("control",),
    "avx_vector_complex_exhausted": ("control",),
    "avx_vector_unnamed_variadic": ("control",),
    "avx_vector_mixed_aggregate": ("control",),
    "avx_vector_union_integer_control": ("control",),
    "avx_vector_mixed_bank_available": ("control",),
    "avx_vector_overflow_32": ("control",),
    "avx_vector_overflow_64": ("control",),
    "explicit_char_array_option": ("control",),
    "explicit_char_option": ("control",),
    "plain_char_unreachable_field": ("control",),
}
_C23_FAMILIES = frozenset(
    {
        "bit_precise",
        "c23_bool_return",
        "c23_variadic_promotions",
        "c23_variadic_bit_int",
        "c23_variadic_bitfield",
        "c23_variadic_half",
        "c23_variadic_long_double",
        "bit_precise_eightbytes",
        "bit_precise_integer_boundary",
        "bit_precise_same_storage",
        "bit_precise_mixed_record",
        "bit_precise_union_boundary",
        "c23_fixed_enum",
        "c23_typeof_unqual",
        "c23_typeof_expression",
        "c23_typeof_parameter",
        "c23_typeof_field",
        "c23_typeof_object",
        "c23_typeof_nested_return",
        "c23_typeof_array_return",
        "c23_typeof_callback_result",
        "c23_typeof_nested_parameter",
        "c23_typeof_nested_object",
        "c23_typeof_typedef_chain",
        "c23_typeof_unqual_expression",
    }
)


_OPTION_TRANSITIONS = {
    **BOUNDARY_OPTIONS,
    **PACKED_VECTOR_OPTIONS,
    "ms_bitfield_profiles": MS_BITFIELD_OPTIONS,
    "trailing_parameter_call_preserved": dict.fromkeys(
        ("old", "control", "break"), ("-O2",)
    ),
    "gcc_bitfield_signedness": {
        "control": ("-fsigned-bitfields",),
        "break": ("-funsigned-bitfields",),
    },
    **dict.fromkeys(
        (
            "avx_vector_target_return",
            "avx512_vector_target_return",
            "avx_vector_target_parameter",
            "avx_vector_target_aggregate_sret",
        ),
        dict.fromkeys(("old", "control", "break"), ("-mno-avx",)),
    ),
    "avx_vector_target_aggregate_return": dict.fromkeys(
        ("old", "control", "break"), ("-mavx",)
    ),
    "gcc_default_call_abi": {
        "control": ("-mabi=sysv",),
        "break": ("-mabi=ms",),
    },
    "gcc_explicit_sysv_call_abi": {"control": ("-mabi=ms",)},
    **dict.fromkeys(
        (
            "avx_vector_exhausted",
            "avx_vector_complex_exhausted",
            "avx_vector_unnamed_variadic",
            "avx_vector_mixed_aggregate",
            "avx_vector_union_integer_control",
            "avx_vector_mixed_bank_available",
        ),
        {"control": ("-mavx",)},
    ),
    **dict.fromkeys(
        (
            "avx_vector_parameter",
            "avx_vector_ms_abi_parameter",
            "avx_vector_mixed_bank_rollback",
            "avx_vector_mixed_bank_sret",
            "avx_vector_last_register",
            "avx_vector_after_x87",
            "avx_vector_complex_prefix",
            "avx_vector_extended_prefix",
            "avx_vector_named_variadic",
            "avx_vector_aggregate_parameter",
            "avx_vector_aggregate_return",
            "avx_vector_nested_aggregate_parameter",
            "avx_vector_nested_aggregate_return",
            "avx_vector_array_parameter",
            "avx_vector_array_return",
            "avx_vector_union_parameter",
            "avx_vector_union_return",
            "avx_mixed_union_result",
        ),
        {"control": ("-mno-avx",), "break": ("-mavx",)},
    ),
    "avx_vector_overflow_32": {"control": ("-mavx",)},
    "avx_vector_overflow_64": {"control": ("-mavx512f",)},
    "avx512_vector_return": {
        "control": ("-mno-avx",),
        "break": ("-mavx512f",),
    },
    "long_double_option": {
        "control": ("-mlong-double-80",),
        "break": ("-mlong-double-64",),
    },
    "long_double_object_format": {
        "control": ("-mlong-double-80",),
        "break": ("-mlong-double-128",),
    },
    **dict.fromkeys(
        (
            "long_double_array_format",
            "long_double_callback_format",
            "long_double_pointer_format",
            "long_double_aggregate_argument",
            "long_double_aggregate_return",
            "complex_long_double_nested_format",
            "gcc_long_double_real_format",
            "gcc_long_double_complex_format",
            "gcc_long_double_array_format",
        ),
        {"control": ("-mlong-double-80",), "break": ("-mlong-double-128",)},
    ),
    "long_double_opaque_control": {"control": ("-mlong-double-128",)},
    "complex_long_double_field_format": {
        "control": ("-mlong-double-80",),
        "break": ("-mlong-double-128",),
    },
    "long_double_binary128_option": {
        "control": ("-mlong-double-80",),
        "break": ("-mlong-double-128",),
    },
    "complex_long_double_option": {
        "control": ("-mlong-double-80",),
        "break": ("-mlong-double-64",),
    },
    "complex_long_double_binary128_option": {
        "control": ("-mlong-double-80",),
        "break": ("-mlong-double-128",),
    },
    **dict.fromkeys(
        NATIVE_RISK,
        {"control": ("-fsigned-char",), "break": ("-funsigned-char",)},
    ),
    "explicit_char_option": {"control": ("-funsigned-char",)},
    "explicit_char_array_option": {"control": ("-funsigned-char",)},
    "plain_char_unreachable_field": {"control": ("-funsigned-char",)},
    "pack_struct_option": {
        "control": ("-fpack-struct=8",),
        "break": ("-fpack-struct=1",),
    },
    "short_enums_option": {
        "control": ("-fno-short-enums",),
        "break": ("-fshort-enums",),
    },
    "ms_bitfield_option": {
        "control": ("-mno-ms-bitfields",),
        "break": ("-mms-bitfields",),
    },
    "pack_enum_options": {
        "control": ("-fpack-struct=8", "-fno-short-enums"),
        "pack_only": ("-fpack-struct=1", "-fno-short-enums"),
        "enum_only": ("-fpack-struct=8", "-fshort-enums"),
        "break": ("-fpack-struct=1", "-fshort-enums"),
    },
}


def compiler_options(family: str, variant: str) -> tuple[str, ...]:
    """Flags applied to both the provider and its header parse."""
    return _OPTION_TRANSITIONS.get(family, {}).get(variant, ())


def language_standard(family: str) -> str:
    if family.startswith("gcc_decimal"):
        return "gnu11"
    return "c2x" if family in _C23_FAMILIES or family.startswith("c23_") else "c11"


def _aggregate_call_probe(family: str, changed: bool, stable: str) -> Probe:
    # Both records occupy two naturally aligned eightbytes. Only the class of
    # the second one changes. With five INTEGER arguments already used, the
    # mixed INTEGER/SSE record fits while the INTEGER/INTEGER record rolls
    # back to the stack and leaves the last integer register for the sentinel.
    element = "long" if changed else "double"
    prefix = "long a, long b, long c, long d, long e, "
    verify_layout = (
        "_Static_assert(sizeof(struct Packet) == 16 && _Alignof(struct Packet) == 8,"
        ' "layout must remain fixed");'
    )
    if family == "aggregate_return_class":
        decl = "struct Packet entry(void)"
        action = "return (struct Packet){17, 29};"
        lowering = r"^define [^\n]*\{ i64, i64 \} @entry\("
    elif family == "aggregate_register_exhaustion":
        decl = f"int entry({prefix}struct Packet value, long sentinel)"
        action = "return value.tag + sentinel;"
        lowering = r"^define [^\n]*ptr [^\n]*byval[^\n]*i64 [^\n]*\)"
    else:
        decl = "int entry(struct Packet value)"
        action = "return value.tag;"
        lowering = r"^define [^\n]*@entry\(i64 [^,]+, i64 [^,)]+\)"
    return Probe(
        f"struct Packet {{ long tag; {element} value; }};\n{decl};",
        f"{verify_layout}\n{decl} {{ {action} }}\n"
        "int witness(void) { return "
        f"_Generic(((struct Packet *)0)->value, long: 29, default: {stable}); }}",
        ir_check=("entry", lowering, changed),
    )


def _typeof_declaration_probe(
    family: str, changed: bool, control: bool, stable: str
) -> Probe:
    base = "long long" if changed else "int"
    header = f"struct Hidden {{ const {base} field; }};\n"
    value = "int" if control else "typeof_unqual(((struct Hidden *)0)->field)"
    if family == "c23_typeof_parameter":
        decl = f"int entry({value} number)"
        return Probe(
            header + decl + ";",
            f"{decl} {{ return sizeof(number) > 4 ? 29 : {stable}; }}\n"
            "int witness(void) { return entry(0); }",
            ir_check=("entry", r"^define [^\n]*@entry\(i64\b", changed),
        )
    if family == "c23_typeof_field":
        return Probe(
            header + f"struct Packet {{ char tag; {value} payload; }};\n"
            "int entry(struct Packet *);",
            "int entry(struct Packet *p) { return "
            f"sizeof(p->payload) > 4 ? 29 : {stable}; }}\n"
            "int witness(void) { return entry(0); }",
        )
    return Probe(
        header + f"extern {value} payload;",
        f"{value} payload;\n"
        f"int witness(void) {{ return sizeof(payload) > 4 ? 29 : {stable}; }}",
    )


def _variadic_register_save_probe(changed: bool, stable: str) -> Probe:
    fixed = "double" if changed else "long"
    decl = f"int entry(long a, long b, long c, long d, long e, {fixed} last, ...)"
    return Probe(
        decl + ";",
        f"{decl} {{\n"
        "    __builtin_va_list ap;\n"
        "    __builtin_va_start(ap, last);\n"
        "    unsigned int offset[2];\n"
        "    __builtin_memcpy(offset, ap, sizeof(offset));\n"
        "    int ok = __builtin_va_arg(ap, long) == 17;\n"
        "    for (int i = 1; i <= 8; ++i) {\n"
        "        double item = __builtin_va_arg(ap, double);\n"
        "        ok &= item == i;\n"
        "    }\n"
        "    ok &= __builtin_va_arg(ap, long) == 23;\n"
        "    __builtin_va_end(ap);\n"
        "    if (!ok) return 99;\n"
        f"    if (offset[0] == 48 && offset[1] == 48) return {stable};\n"
        "    if (offset[0] == 40 && offset[1] == 64) return 29;\n"
        "    return 99;\n"
        "}\n"
        "int witness(void) {\n"
        "    return entry(0, 0, 0, 0, 0, 0, 17L, 1., 2., 3., 4., 5., 6., 7., 8., 23L);\n"
        "}",
        ir_check=("entry", r"^define [^\n]*double [^,]+, \.\.\.\)", changed),
    )


def _preserved_register_probe(family: str, changed: bool, control: bool) -> Probe:
    convention = family.removesuffix("_registers")
    literal = f"__{convention}__" if control else convention
    prefix = "" if changed else f"__attribute__(({literal})) "
    header = f"{prefix}void entry(void);"
    if convention == "preserve_all":
        register, load, store = "xmm7", "movd %eax, %xmm7", "movd %xmm7, %eax"
        clobber = "movd %0, %%xmm7"
    else:
        register, load, store = "r10", "movl %eax, %r10d", "movl %r10d, %eax"
        clobber = "movl %0, %%r10d"
    return Probe(
        header,
        f'{prefix}void entry(void) {{ __asm__ volatile ("{clobber}" '
        f': : "r"(29) : "{register}"); }}\n'
        "int witness(void) { return 17; }",
        client=frozen_register_client(("movl $17, %eax", load), (store,)),
        ir_check=("entry", rf"^define [^\n]*\b{convention}cc\b", not changed),
    )


def _call_fixture(
    family: str, changed: bool, control: bool, stable: str
) -> Probe | None:
    marker = "29" if changed else stable
    if family in {"preserve_most_registers", "preserve_all_registers"}:
        return _preserved_register_probe(family, changed, control)
    if family == "regcall_parameter":
        spelling = "__regcall__" if control else "regcall"
        prefix = "" if changed else f"__attribute__(({spelling})) "
        return Probe(
            f'{prefix}unsigned int entry(unsigned int value) __asm__("entry");',
            f"{prefix}unsigned int entry(unsigned int value) {{ return value; }}\n"
            "int witness(void) { return 17; }",
            # regcall uses EAX for the first integer. SysV uses EDI.
            client=frozen_register_client(("movl $17, %eax", "movl $29, %edi"), ()),
            ir_check=("entry", r"^define [^\n]*\bx86_regcallcc\b", not changed),
        )
    if family in {"gcc_default_call_abi", "gcc_explicit_sysv_call_abi"}:
        prefix = (
            "__attribute__((sysv_abi)) "
            if family == "gcc_explicit_sysv_call_abi"
            else ""
        )
        return Probe(
            f"{prefix}int entry(int value);",
            f"{prefix}int entry(int value) {{ return value; }}\n"
            "__attribute__((sysv_abi)) int witness(void) { return 17; }",
            client=frozen_register_client(
                ("movl $17, %edi", "movl $29, %ecx"), (), stack_bytes=40
            ),
            asm_check=rf"\bmovl[ \t]+%{'ecx' if changed else 'edi'},",
            witness_declaration="__attribute__((sysv_abi)) int witness(void);",
        )
    if family == "trailing_parameter_call_preserved":
        integer = "signed int" if control else "int"
        unused = "" if changed else ", int unused"
        declaration = f"int entry({integer} value, int tag{unused})"
        return Probe(
            declaration + ";",
            declaration + " { return value + tag; }\nint witness(void) { return 17; }",
            client="int main(void) { return entry(13, 4, 99); }\n",
            asm_check=r"\bleal?\s+\(%rdi,%rsi\),\s*%eax",
        )
    if family == "vector":
        size = 16 if changed else 8
        return Probe(
            f"typedef int Vec __attribute__((vector_size({size})));\nVec entry(void);",
            "Vec entry(void) { return (Vec){0}; }\n"
            f"int witness(void) {{ return sizeof(entry()) > 8 ? 29 : {stable}; }}",
            ir_check=("entry", r"^define [^\n]*<4 x i32> @entry", changed),
        )
    if family == "variadic":
        params = "int fixed, ..." if changed else "int fixed"
        return Probe(
            f"int entry({params});",
            f"int entry({params}) {{ return fixed; }}\n"
            f"int witness(void) {{ return {marker}; }}",
            ir_check=("entry", r"\.\.\.", changed),
        )
    if family == "variadic_register_save":
        return _variadic_register_save_probe(changed, stable)
    if family == "old_style_parameter":
        proto = "int entry(float);" if changed else "int entry();"
        decl = "int entry(float value)" if changed else "int entry(value) float value;"
        return Probe(
            proto,
            f"{decl} {{ return value > 0; }}\nint witness(void) {{ return {marker}; }}",
            ir_check=("entry", r"^define [^\n]*@entry\(float\b", changed),
        )
    if family in {
        "callback_parameter",
        "callback_return",
        "flexible_callback",
        "renamed_flexible_callback",
    }:
        arg = "double" if changed else "int"
        if family == "callback_return":
            decl = f"int (*entry(void))({arg})"
            header = f"{decl};"
            body = f"static int invoke({arg} x) {{ return x; }}\n{decl} {{ return invoke; }}"
            lowering = ("invoke", r"^define [^\n]*@invoke\(double\b", changed)
        elif family == "callback_parameter":
            callback = "callback" if control else "(*callback)"
            decl = f"int entry(int {callback}({arg}))"
            header = f"{decl};"
            body = f"{decl} {{ return callback(17); }}"
            lowering = ("entry", r"\bcall i32 %\w+\(double\b", changed)
        else:
            extent = "0" if control else ""
            field = (
                "entries"
                if family == "renamed_flexible_callback" and (control or changed)
                else "callbacks"
            )
            header = (
                f"struct Packet {{ int count; int (*{field}[{extent}])({arg}); }};\n"
                "int entry(const struct Packet *p);"
            )
            body = f"int entry(const struct Packet *p) {{ return p->{field}[0](17); }}"
            lowering = ("entry", r"\bcall i32 %\w+\(double\b", changed)
        return Probe(
            header,
            body + f"\nint witness(void) {{ return {marker}; }}",
            ir_check=lowering,
        )
    return None


def _bit_field_layout_probe(family: str, changed: bool, stable: str) -> Probe:
    marker, value = ("value", "marker") if changed else ("marker", "value")
    if family == "zero_width_bit_field":
        record = f"struct Packet {{ unsigned {marker}:5; unsigned :0; unsigned {value}:5; }};"
        size = 8
    else:
        record = (
            "struct __attribute__((packed)) Packet { unsigned prefix:30; "
            f"unsigned {value}:5; unsigned {marker}:5; }};"
        )
        size = 5
    return Probe(
        record + "\nint entry(const struct Packet *);",
        f'_Static_assert(sizeof(struct Packet) == {size}, "size must stay fixed");\n'
        "int entry(const struct Packet *p) { return p->value; }\n"
        f"int witness(void) {{ return {stable}; }}",
        client=(
            "int main(void) {\n"
            "    struct Packet packet = { .marker = 29, .value = 17 };\n"
            "    return entry(&packet);\n}\n"
        ),
    )


def _anonymous_aggregate_probe(changed: bool, control: bool) -> Probe:
    first, second = ("high", "low") if changed else ("low", "high")
    member_type = "unsigned int" if control else "unsigned"
    return Probe(
        "struct Packet { union { "
        f"struct {{ {member_type} {first}; {member_type} {second}; }}; "
        "unsigned long long raw; }; };\n"
        "int entry(const struct Packet *);",
        '_Static_assert(sizeof(struct Packet) == 8, "aggregate size stays fixed");\n'
        f'_Static_assert(__builtin_offsetof(struct Packet, low) == {4 if changed else 0}, "promoted member offset");\n'
        "int entry(const struct Packet *p) { return (int)p->low; }\n"
        "int witness(void) { return 17; }",
        client=(
            "int main(void) {\n"
            "    struct Packet packet = { .low = 17, .high = 29 };\n"
            "    return entry(&packet);\n}\n"
        ),
    )


def _nested_aggregate_alignment_probe(changed: bool, control: bool) -> Probe:
    align = 16 if changed else 8
    member_alignment = (
        f"_Alignas({align})" if control else f"__attribute__((aligned({align})))"
    )
    header = (
        f"struct Cell {{ {member_alignment} unsigned long code; unsigned long suffix; }};\n"
        "struct Packet { _Alignas(64) unsigned long marker; struct Cell child; };\n"
        "int entry(const struct Packet *);"
    )
    return Probe(
        header,
        f"""#include <stddef.h>
_Static_assert(sizeof(struct Cell) == 16, "child extent stays fixed");
_Static_assert(_Alignof(struct Cell) == {align}, "child alignment");
_Static_assert(sizeof(struct Packet) == 64 && _Alignof(struct Packet) == 64,
               "outer size and alignment stay fixed");
_Static_assert(offsetof(struct Packet, child.code) == {align}, "nested offset");
int entry(const struct Packet *packet) {{
    return packet->marker == 11 ? (int)packet->child.code : 99;
}}
int witness(void) {{ return 17; }}
""",
        client="""#include <stddef.h>
int main(void) {
    _Static_assert(offsetof(struct Packet, child.code) == 8, "original client offset");
    struct Packet packet = {.marker = 11, .child = {.code = 17, .suffix = 29}};
    return entry(&packet);
}
""",
    )


def _gcc_bitfield_signedness_probe() -> Probe:
    return Probe(
        "struct Packet { int code : 3; unsigned marker : 5; };\n"
        "int entry(const struct Packet *);",
        '_Static_assert(sizeof(struct Packet) == sizeof(int), "aggregate size stays fixed");\n'
        "int entry(const struct Packet *p) { return p->code < 0 ? 17 : 29; }\n"
        "int witness(void) { return 17; }",
        client=(
            "int main(void) { struct Packet p = { .code = -1, .marker = 9 }; "
            "return entry(&p); }\n"
        ),
    )


def _transparent_union_probe(family: str, changed: bool, control: bool) -> Probe:
    equivalent = family == "transparent_union_equivalent"
    packed = (
        ""
        if equivalent
        else "struct __attribute__((packed, aligned(16))) Nested { char tag; long value; };\n"
    )
    alternate = "long double extended;" if equivalent else "struct Nested nested;"
    attr = ""
    if not changed and not (equivalent and control):
        spelling = "__transparent_union__" if control else "transparent_union"
        attr = f"__attribute__(({spelling})) "
    return Probe(
        f"{packed}union {attr}Packet {{ __int128 integer; {alternate} }};\n"
        "int entry(union Packet);",
        '_Static_assert(sizeof(union Packet) == 16, "union extent stays fixed");\n'
        "int entry(union Packet p) { return p.integer == 17 ? 17 : 29; }\n"
        "int witness(void) { return entry((union Packet){.integer = 17}); }",
        ir_check=(
            "entry",
            r"^define [^\n]*@entry\([^\n]*\bbyval\(%union.Packet\)",
            changed,
        ),
    )


def _fixed_stack_overaligned(family: str, changed: bool, control: bool) -> Probe:
    hidden_result = family.endswith("_sret")
    fixed = "long a, long b, long c, long d, long e"
    if not hidden_result:
        fixed += ", long f"
    result = "struct Result" if hidden_result else "int"
    align = 64 if changed else 32
    alignment = (
        f"_Alignas({align})" if control else f"__attribute__((aligned({align})))"
    )
    declaration = f"{result} entry({fixed}, long lead, struct Packet value, long tail)"
    output = (
        "return (struct Result){{observed, 0, 0}};"
        if hidden_result
        else "return observed;"
    )
    parameters = (
        "pushq %r12",
        "movq %rsp, %r12",
        "andq $-64, %rsp",
        "subq $192, %rsp",
        "movq $11, (%rsp)",
        "movq $17, 32(%rsp)",
        "movq $29, 64(%rsp)",
        "movq $23, 96(%rsp)",
        "movq $23, 128(%rsp)",
    )
    after = ("movl 160(%rsp), %eax",) if hidden_result else ()
    if hidden_result:
        parameters += ("leaq 160(%rsp), %rdi",)
    return Probe(
        f"struct Packet {{ {alignment} unsigned long words[8]; }};\n"
        "struct Result { long words[3]; };\n"
        f"{declaration};",
        '_Static_assert(sizeof(struct Packet) == 64, "the argument extent stays fixed");\n'
        f"{declaration} {{\n"
        "    int observed = lead == 11 && tail == 23 ? (int)value.words[0] : 99;\n"
        f"    {output}\n"
        "}",
        client=frozen_register_client(
            parameters, (*after, "movq %r12, %rsp", "popq %r12")
        ),
        ir_check=("entry", rf"byval\(%struct.Packet\) align {align}\b", True),
        witness_declaration="",
    )


def _atomic_aggregate_storage(size: int, changed: bool, control: bool) -> Probe:
    atomic_size = 1 << (size - 1).bit_length()
    type_name = (
        "_Atomic(struct Cell)" if changed else "Cell" if control else "struct Cell"
    )
    offset = atomic_size if changed else 1
    extent = atomic_size if changed else size
    return Probe(
        f"struct Cell {{ unsigned char octets[{size}]; }};\n"
        "typedef struct Cell Cell;\n"
        f"struct Packet {{ _Alignas(64) unsigned char marker; {type_name} value; char tail; }};\n"
        "int entry(const struct Packet *);",
        "#include <stddef.h>\n"
        '_Static_assert(sizeof(struct Packet) == 64, "outer extent stays fixed");\n'
        f'_Static_assert(sizeof({type_name}) == {extent}, "value extent");\n'
        f'_Static_assert(offsetof(struct Packet, value) == {offset}, "value offset");\n'
        "int entry(const struct Packet *packet) {\n"
        "    const unsigned char *bytes = (const unsigned char *)packet;\n"
        "    return bytes[offsetof(struct Packet, value)];\n"
        "}",
        client=(
            "#include <stddef.h>\n"
            "int main(void) {\n"
            "    struct Packet packet = {0};\n"
            "    unsigned char *bytes = (unsigned char *)&packet;\n"
            "    bytes[offsetof(struct Packet, value)] = 17;\n"
            f"    bytes[{atomic_size}] = 29;\n"
            "    return entry(&packet);\n"
            "}"
        ),
        witness_declaration="",
    )


def _atomic_scalar_array(family: str, changed: bool, control: bool) -> Probe:
    nested = family == "atomic_scalar_nested_array"
    scalar = (
        "_Atomic(Sample)" if changed else "Sample" if control else "double _Complex"
    )
    record = "Matrix" if nested else "Packet"
    if nested:
        declarations = (
            f"struct Matrix {{ unsigned char marker; {scalar} values[2][2]; }};\n"
            "struct Packet { _Alignas(64) struct Matrix inner; };\n"
        )
        access = "inner.values[1][1]"
        stride = 48
    else:
        declarations = f"struct Packet {{ _Alignas(64) unsigned char marker; {scalar} values[2]; }};\n"
        access = "values[1]"
        stride = 16
    offset = 16 if changed else 8
    return Probe(
        "typedef double _Complex Sample;\n"
        + declarations
        + "int entry(const struct Packet *);",
        "#include <stddef.h>\n"
        f'_Static_assert(sizeof({scalar}) == 16, "element extent");\n'
        f'_Static_assert(sizeof(struct Packet) == {128 if nested else 64}, "fixed outer extent");\n'
        f'_Static_assert(offsetof(struct {record}, values) == {offset}, "array offset");\n'
        "int entry(const struct Packet *packet) {\n"
        "    const unsigned char *bytes = (const unsigned char *)packet;\n"
        f"    return bytes[offsetof(struct Packet, {access})];\n"
        "}",
        client=(
            "#include <stddef.h>\n"
            "int main(void) {\n"
            "    struct Packet packet = {0};\n"
            "    unsigned char *bytes = (unsigned char *)&packet;\n"
            f"    bytes[offsetof(struct Packet, {access})] = 17;\n"
            f"    bytes[{16 + stride}] = 29;\n"
            "    return entry(&packet);\n"
            "}"
        ),
        witness_declaration="",
    )


def _layout_fixture(
    family: str, changed: bool, control: bool, stable: str
) -> Probe | None:
    if family.startswith("sse_spill_"):
        return sse_spill_order(family, changed, control)
    if family == "aggregate_mixed_memory_return":
        return mixed_memory_return(changed, control)
    if family == "aggregate_sse_return_bank":
        return sse_return_bank(changed, control)
    if family == "aggregate_sse_argument_bank":
        return sse_argument_bank(changed, control)
    if family in {"atomic_scalar_array", "atomic_scalar_nested_array"}:
        return _atomic_scalar_array(family, changed, control)
    if family.startswith(("atomic_aggregate_", "gcc_atomic_aggregate_")):
        return _atomic_aggregate_storage(
            int(family.rsplit("_", 1)[1]), changed, control
        )
    if family == "anonymous_aggregate":
        return _anonymous_aggregate_probe(changed, control)
    if family == "nested_aggregate_alignment":
        return _nested_aggregate_alignment_probe(changed, control)
    if family == "gcc_bitfield_signedness":
        return _gcc_bitfield_signedness_probe()
    if family in {"transparent_union", "transparent_union_equivalent"}:
        return _transparent_union_probe(family, changed, control)
    if family in {"fixed_stack_overaligned", "fixed_stack_overaligned_sret"}:
        return _fixed_stack_overaligned(family, changed, control)
    if family in {"aggregate_argument", "aggregate_return"}:
        bound = 5 if changed else 1
        decl = (
            "int entry(struct Packet value)"
            if family.endswith("argument")
            else "struct Packet entry(void)"
        )
        action = (
            "return value.words[0];"
            if family.endswith("argument")
            else "return (struct Packet){{0}};"
        )
        ir_pattern = (
            r"^define [^\n]*@entry\(ptr\b"
            if family.endswith("argument")
            else r"^define [^\n]*\bsret\b"
        )
        return Probe(
            f"struct Packet {{ long words[{bound}]; }};\n{decl};",
            f"{decl} {{ {action} }}\n"
            f"int witness(void) {{ return sizeof(struct Packet) > sizeof(long) ? 29 : {stable}; }}",
            ir_check=("entry", ir_pattern, changed),
        )
    if family in {
        "aggregate_argument_class",
        "aggregate_return_class",
        "aggregate_register_exhaustion",
    }:
        return _aggregate_call_probe(family, changed, stable)
    if family in {"zero_width_bit_field", "straddling_bit_field"}:
        return _bit_field_layout_probe(family, changed, stable)
    if family == "packed":
        attr = "__attribute__((packed)) " if changed else ""
        return Probe(
            f"struct {attr}Packet {{ char tag; int value; }};\nint entry(const struct Packet *);",
            "int entry(const struct Packet *p) { return p->value; }\n"
            f"int witness(void) {{ return __builtin_offsetof(struct Packet, value) == 1 ? 29 : {stable}; }}",
        )
    if family == "union":
        extra = "long wide;" if changed else ""
        return Probe(
            f"union Packet {{ int value; {extra} }};\nint entry(const union Packet *);",
            "int entry(const union Packet *p) { return p->value; }\n"
            f"int witness(void) {{ return sizeof(union Packet) > sizeof(int) ? 29 : {stable}; }}",
        )
    if family == "flexible_array":
        element = "short" if changed else "char"
        return Probe(
            f"struct Packet {{ int length; {element} items[]; }};\nint entry(const struct Packet *);",
            "int entry(const struct Packet *p) { return p->length; }\n"
            f"int witness(void) {{ return sizeof(((struct Packet *)0)->items[0]) > 1 ? 29 : {stable}; }}",
        )
    if family == "flexible_matrix":
        bound = 4 if changed else 2
        return Probe(
            f"struct Packet {{ int length; int items[][{bound}]; }};\nint entry(const struct Packet *);",
            "int entry(const struct Packet *p) { return p->length; }\n"
            f"int witness(void) {{ return sizeof(((struct Packet *)0)->items[0]) > 2 * sizeof(int) ? 29 : {stable}; }}",
        )
    if family == "enum_width":
        value = "0x10000" if changed else "7"
        return Probe(
            f"enum __attribute__((packed)) Packet {{ FIRST = 0, LAST = {value} }};\nint entry(enum Packet);",
            "int entry(enum Packet p) { return p == FIRST; }\n"
            f"int witness(void) {{ return sizeof(enum Packet) > 1 ? 29 : {stable}; }}",
        )
    return None


def _typeof_wrapped_probe(
    family: str, changed: bool, control: bool, stable: str
) -> Probe:
    base = "long long" if changed else "int"
    header = f"struct Hidden {{ const {base} field; }};\n"
    value = "int" if control else "typeof_unqual(((struct Hidden *)0)->field)"
    if family == "c23_typeof_nested_parameter":
        decl = f"int entry({value} **pointer)"
        return Probe(
            header + decl + ";",
            f"{decl} {{ return sizeof(**pointer) > 4 ? 29 : {stable}; }}\n"
            "int witness(void) { return entry(0); }",
        )
    if family == "c23_typeof_nested_object":
        decl = f"{value} **payload"
        return Probe(
            header + f"extern {decl};",
            f"{decl};\nint witness(void) {{ return sizeof(**payload) > 4 ? 29 : {stable}; }}",
        )
    if family == "c23_typeof_nested_return":
        decl = f"{value} **entry(void)"
    else:
        header += f"typedef {value} Element;\ntypedef Element *Pointer;\n"
        decl = "Pointer *entry(void)"
    return Probe(
        header + decl + ";",
        f"{decl} {{ static {base} item; static {base} *pointer = &item; return &pointer; }}\n"
        f"int witness(void) {{ return sizeof(**entry()) > 4 ? 29 : {stable}; }}",
    )


def _typeof_fixture(
    family: str, changed: bool, control: bool, stable: str
) -> Probe | None:
    if family == "c23_typeof_unqual":
        base = "long long" if changed else "int"
        result = "int" if control else f"typeof_unqual(const {base})"
        return Probe(
            f"{result} entry(void);",
            f"{result} entry(void) {{ return 0; }}\n"
            f"int witness(void) {{ return sizeof(entry()) > 4 ? 29 : {stable}; }}",
            ir_check=("entry", r"\bi64 @entry\(", changed),
        )
    if family in {"c23_typeof_expression", "c23_typeof_unqual_expression"}:
        qualified = family == "c23_typeof_unqual_expression"
        base = "long long" if changed else "int"
        operator = "typeof_unqual" if qualified else "typeof"
        operand = (
            "((struct Hidden *)0)->field"
            if qualified
            else "((struct Hidden *)0)->field + 0"
        )
        result = "int" if control else f"{operator}({operand})"
        # The operand has identical spelling in old and new, but depends on a
        # private record. The ABI witness observes the actual return lowering.
        return Probe(
            f"struct Hidden {{ {'const ' if qualified else ''}{base} field; }};\n"
            f"{result} entry(void);",
            f"{result} entry(void) {{ return 0; }}\n"
            f"int witness(void) {{ return sizeof(entry()) > 4 ? 29 : {stable}; }}",
            ir_check=("entry", r"\bi64 @entry\(", changed),
        )
    if family in {"c23_typeof_parameter", "c23_typeof_field", "c23_typeof_object"}:
        return _typeof_declaration_probe(family, changed, control, stable)
    if family in {
        "c23_typeof_nested_return",
        "c23_typeof_nested_parameter",
        "c23_typeof_nested_object",
        "c23_typeof_typedef_chain",
    }:
        return _typeof_wrapped_probe(family, changed, control, stable)
    return None


def _declaration_fixture(
    family: str, changed: bool, control: bool, stable: str
) -> Probe | None:
    marker = "29" if changed else stable
    if family == "c23_fixed_enum":
        underlying = "unsigned int" if changed else "unsigned char"
        return Probe(
            f"enum Packet : {underlying} {{ FIRST = 0 }};\nint entry(enum Packet);",
            "int entry(enum Packet p) { return p == FIRST; }\n"
            f"int witness(void) {{ return sizeof(enum Packet) > 1 ? 29 : {stable}; }}",
        )
    if family == "atomic":
        param = "_Atomic(int) *p" if changed else "int *p"
        return Probe(
            f"int entry({param});",
            f"int entry({param}) {{ return *p; }}\n"
            f"int witness(void) {{ return {marker}; }}",
            ir_check=("entry", r"\bload atomic\b", changed),
        )
    if family == "atomic_record_field":
        member = (
            "_Atomic(struct Pair)"
            if changed
            else "PairAlias"
            if control
            else "struct Pair"
        )
        initialize = (
            "atomic_store(&bucket.pair, ((struct Pair){17, 29}));"
            if changed
            else "bucket.pair = (struct Pair){17, 29};"
        )
        offset = 8 if changed else 4
        return Probe(
            "struct Pair { int first; int second; };\n"
            "typedef struct Pair PairAlias;\n"
            f"struct Bucket {{ unsigned char prefix; {member} pair; }};\n"
            "const struct Bucket *entry(void);",
            "#include <stdatomic.h>\n"
            f'_Static_assert(__builtin_offsetof(struct Bucket, pair) == {offset}, "member offset");\n'
            "static struct Bucket bucket;\n"
            f"static void __attribute__((constructor)) init(void) {{ {initialize} }}\n"
            "const struct Bucket *entry(void) { return &bucket; }\n"
            "int witness(void) { return 17; }",
            client=(
                "#include <stddef.h>\n#include <string.h>\n"
                "int main(void) {\n"
                "    int observed;\n"
                "    const char *bytes = (const char *)entry();\n"
                "    memcpy(&observed, bytes + offsetof(struct Bucket, pair), sizeof observed);\n"
                "    return observed == 17 ? 17 : 29;\n"
                "}\n"
            ),
        )
    if family in {"array_object", "tls"}:
        storage = "_Thread_local " if family == "tls" else ""
        bound = 4 if changed else 2
        return Probe(
            f"extern {storage}int payload[{bound}];",
            f"{storage}int payload[{bound}] = {{17}};\n"
            f"int witness(void) {{ return sizeof(payload) > 2 * sizeof(int) ? 29 : payload[0]; }}",
        )
    if family == "object_alignment":
        alignment = 16 if changed else 64
        specifier = (
            f"__attribute__((aligned({alignment})))"
            if control
            else f"_Alignas({alignment})"
        )
        decl = f"{specifier} unsigned char payload[16]"
        return Probe(
            f"extern {decl};",
            f"{decl} = {{17}};\n"
            '_Static_assert(sizeof(payload) == 16, "object size must stay fixed");\n'
            f"int witness(void) {{ return __alignof__(payload) == 64 ? {stable} : 29; }}",
        )
    if family == "vla_parameter_expression":
        bound = (
            "rows * columns"
            if changed
            else "rows + (columns)"
            if control
            else "rows + columns"
        )
        declaration = f"int entry(int rows, int columns, const int (*matrix)[{bound}])"
        return Probe(
            declaration + ";",
            declaration + " { return matrix[1][0]; }",
            client=(
                "int main(void) {\n"
                "    int data[3][5] = {{0}};\n"
                "    data[1][0] = 17; data[1][1] = 29;\n"
                "    return entry(2, 3, data);\n"
                "}\n"
            ),
            ir_check=("entry", r"\bmul nsw i32" if changed else r"\badd nsw i32", True),
            witness_declaration="",
        )
    if family == "vla_parameter":
        element = "long" if changed else "int"
        declarator = "rows[][columns]" if control else "(*rows)[columns]"
        decl = f"int entry(int columns, const {element} {declarator})"
        return Probe(
            f"{decl};",
            f"{decl} {{ return sizeof(rows[0]) == 8 ? 17 : 29; }}\n"
            "int witness(void) { return 17; }",
            client=(
                "int main(void) { const int input[2][2] = {{0}}; "
                "return entry(2, input); }\n"
            ),
            ir_check=("entry", rf"mul nuw i64 {8 if changed else 4},", True),
        )
    if family == "array_parameter":
        bound = 4 if changed else 2
        declarator = "matrix[]" if control else "(*matrix)"
        return Probe(
            f"int entry(int {declarator}[{bound}]);",
            f"int entry(int {declarator}[{bound}]) {{ return matrix[1][0]; }}\n"
            f"int witness(void) {{ return sizeof(int[{bound}]) > 2 * sizeof(int) ? 29 : {stable}; }}",
        )
    if family == "c23_typeof_callback_result":
        arg = "double" if changed else "int"
        direct = f"int (*entry(void))({arg})"
        declaration = direct if control else f"typeof((int (*)({arg}))0) entry(void)"
        return Probe(
            f"{declaration};",
            f"static int callback({arg} value) {{ return value == 3 ? {marker} : 1; }}\n"
            f"{direct} {{ return callback; }}\n"
            "int witness(void) { return entry()(3); }",
            ir_check=("witness", r"call i32 %[^\s(]+\(double noundef", changed),
        )
    if family == "c23_typeof_array_return":
        element = "long long" if changed else "int"
        direct = f"{element} (*entry(void))[3]"
        declaration = (
            direct if control else "typeof(&((struct Hidden *)0)->samples) entry(void)"
        )
        return Probe(
            f"struct Hidden {{ {element} samples[3]; }};\n{declaration};",
            f"static {element} storage[2][3] = {{{{0}}, {{17}}}};\n"
            f"{direct} {{ return &storage[0]; }}\n"
            "int witness(void) { return 17; }",
            client="int main(void) { return entry()[1][0] == 17 ? 17 : 29; }",
        )
    if family == "array_return":
        bound = 4 if changed else 2
        decl = f"int (*entry(void))[{bound}]"
        return Probe(
            f"{decl};",
            f"{decl} {{ static int row[{bound}]; return &row; }}\n"
            f"int witness(void) {{ return sizeof(*entry()) > 2 * sizeof(int) ? 29 : {stable}; }}",
        )
    return None


def _elf_fixture(
    family: str, changed: bool, _control: bool, stable: str
) -> Probe | None:
    if family == "symbol_version":
        version = 2 if changed else 1
        return Probe(
            "int entry(void);",
            f"int entry(void) {{ return {stable}; }}\nint witness(void) {{ return 17; }}",
            client="int main(void) { return entry(); }\n",
            flags=(f"-Wl,--version-script=version-{version}.map",),
        )
    if family == "visibility":
        attr = '__attribute__((visibility("hidden"))) ' if changed else ""
        return Probe(
            f"{attr}int entry(void);",
            f"int entry(void) {{ return {stable}; }}\nint witness(void) {{ return 17; }}",
            client="int main(void) { return entry(); }\n",
        )
    if family == "weak_binding":
        attr = "__attribute__((weak)) " if changed else ""
        return Probe(
            "int entry(void);",
            f"{attr}int entry(void) {{ return {stable}; }}\nint witness(void) {{ return 17; }}",
            client="int main(void) { return entry(); }\n",
            ir_check=("entry", r"^define weak [^\n]*@entry\(", changed),
        )
    if family == "ifunc":
        entry = f"int entry(void) {{ return {stable}; }}\n"
        if changed:
            entry = (
                "static int impl(void) { return 17; }\n"
                "static int (*resolve(void))(void) { return impl; }\n"
                'int entry(void) __attribute__((ifunc("resolve")));\n'
            )
        return Probe(
            "int entry(void);",
            entry + "int witness(void) { return 17; }",
            client="int main(void) { return entry(); }\n",
        )
    return None


def _option_fixture(
    family: str, changed: bool, _control: bool, _stable: str
) -> Probe | None:
    if family == "ms_bitfield_option":
        width, offset = (12, 8) if changed else (4, 1)
        return Probe(
            "struct Packet { unsigned char first:3; unsigned second:5; "
            "unsigned char tail; };\n"
            "extern struct Packet exemplar;\nint entry(const void *);",
            f'_Static_assert(sizeof(struct Packet) == {width}, "packet width");\n'
            f'_Static_assert(__builtin_offsetof(struct Packet, tail) == {offset}, "tail");\n'
            "struct Packet exemplar;\n"
            "int entry(const void *packet) {\n"
            "    return ((const unsigned char *)packet)["
            "__builtin_offsetof(struct Packet, tail)];\n"
            "}\nint witness(void) { return 17; }",
            client=(
                "int main(void) {\n"
                "    unsigned char storage[12] = {[1] = 17, [8] = 29};\n"
                "    return entry(storage);\n}\n"
            ),
        )
    if family == "plain_char_parameter_option":
        return Probe(
            "int entry(char value);",
            "int entry(char value) { return value < 0 ? 17 : 29; }\n"
            "int witness(void) { return 17; }",
            client="int main(void) { return entry((char)0xff); }\n",
            ir_check=("entry", r"^define [^\n]*@entry\(i8[^\n]*\bzeroext\b", changed),
        )
    if family == "plain_char_return_option":
        return Probe(
            "char entry(void);",
            "char entry(void) { return (char)0xff < 0 ? 17 : 29; }\n"
            "int witness(void) { return 17; }",
            client="int main(void) { return entry(); }\n",
            ir_check=("entry", r"^define [^\n]*\bzeroext i8 @entry\(", changed),
        )
    if family == "plain_char_alias_option":
        return Probe(
            "typedef char Byte;\ntypedef Byte Alias;\nint entry(Alias value);",
            "int entry(Alias value) { return value < 0 ? 17 : 29; }\n"
            "int witness(void) { return 17; }",
            client="int main(void) { return entry((Alias)0xff); }\n",
            ir_check=("entry", r"^define [^\n]*@entry\(i8[^\n]*\bzeroext\b", changed),
        )
    if family == "plain_char_object_option":
        return Probe(
            "extern char public_byte;\nint entry(void);",
            "char public_byte;\n"
            "int entry(void) { return public_byte < 0 ? 17 : 29; }\n"
            "int witness(void) { return 17; }",
            client="int main(void) { public_byte = (char)0xff; return entry(); }\n",
            ir_check=("entry", r"\bzext i8 .* to i32", changed),
        )
    if family == "plain_char_field_option":
        return Probe(
            "struct Packet { char code; };\nint entry(const struct Packet *);",
            "int entry(const struct Packet *packet) { return packet->code < 0 ? 17 : 29; }\n"
            "int witness(void) { return 17; }",
            client=(
                "int main(void) {\n"
                "    struct Packet packet = {.code = (char)0xff};\n"
                "    return entry(&packet);\n}\n"
            ),
            ir_check=("entry", r"\bzext i8 .* to i32", changed),
        )
    if family == "plain_char_unreachable_field":
        return Probe(
            "struct Unused { char code; };\nint entry(void);",
            "__attribute__((used)) static int internal(const struct Unused *value) {\n"
            "    return value->code < 0 ? 17 : 29;\n"
            "}\nint entry(void) { return 17; }\nint witness(void) { return entry(); }",
            client="int main(void) { return entry(); }\n",
            ir_check=(
                "internal",
                r"\bzext i8 .* to i32",
                _control,
            ),
        )
    if family == "explicit_char_option":
        return Probe(
            "unsigned char entry(signed char value);",
            "unsigned char entry(signed char value) { return value < 0 ? 17 : 29; }\n"
            "int witness(void) { return 17; }",
            client="int main(void) { return entry(-1); }\n",
            ir_check=(
                "entry",
                r"^define [^\n]*\bzeroext i8 @entry\(i8[^\n]*\bsignext\b",
                True,
            ),
        )
    if family == "pack_struct_option":
        return Probe(
            "struct Packet { char tag; int value; };\nint entry(const struct Packet *);",
            "int entry(const struct Packet *p) {\n"
            "    const unsigned char *bytes = (const unsigned char *)p;\n"
            "    return bytes[__builtin_offsetof(struct Packet, value)];\n"
            "}\nint witness(void) { return __builtin_offsetof(struct Packet, value) == 4 ? 17 : 29; }",
            client=(
                "int main(void) {\n"
                "    struct Packet packet = {.tag = 0, .value = 17};\n"
                "    ((unsigned char *)&packet)[1] = 29;\n"
                "    return entry(&packet);\n}\n"
            ),
        )
    if family == "pack_enum_options":
        return Probe(
            "enum Mode { MODE_OFF = 0, MODE_ON = 127 };\n"
            "struct Packet { unsigned char tag; enum Mode mode; unsigned int value; };\n"
            "int entry(const struct Packet *);",
            "int entry(const struct Packet *packet) { return packet->tag; }\n"
            "int witness(void) {\n"
            "    unsigned int width = sizeof(enum Mode);\n"
            "    unsigned int offset = __builtin_offsetof(struct Packet, value);\n"
            "    if (width == 4 && offset == 8) return 17;\n"
            "    if (width == 4 && offset == 5) return 29;\n"
            "    if (width == 1 && offset == 4) return 30;\n"
            "    if (width == 1 && offset == 2) return 31;\n"
            "    return 99;\n}\n",
        )
    if family == "short_enums_option":
        return Probe(
            "enum Mode { MODE_OFF = 0, MODE_ON = 127 };\nenum Mode entry(void);",
            "enum Mode entry(void) { return MODE_ON; }\n"
            "int witness(void) { return sizeof(enum Mode) == 1 ? 29 : 17; }",
            ir_check=("entry", r"^define [^\n]*\bi8 @entry\(", changed),
        )
    return None


def _fixture(family: str, changed: bool, control: bool) -> Probe:
    if family in BOUNDARY_FINDINGS:
        return boundary(family, changed, control)
    if family in PACKED_VECTOR_OPTIONS:
        return packed_vector(family, changed)
    stable = "16 + 1" if control else "17"
    for build in (
        _call_fixture,
        scalar_fixture,
        vector_fixture,
        _layout_fixture,
        _typeof_fixture,
        _declaration_fixture,
        _option_fixture,
        _elf_fixture,
    ):
        if probe := build(family, changed, control, stable):
            return probe
    raise ValueError(f"unknown native C ABI witness {family!r}")


def build_native(folder: Path, family: str, variant: str, cc: str) -> Probe:
    probe = _fixture(family, variant == "break", variant == "control")
    (folder / "api.h").write_text(f"{probe.header}\n{probe.witness_declaration}\n")
    (folder / "api.c").write_text('#include "api.h"\n' + probe.body + "\n")
    if family == "variadic_promoted_callback":
        signature = (
            "int handle(float v)" if variant == "break" else "int handle(v) float v;"
        )
        (folder / "callback.c").write_text(
            '#include "api.h"\n' + signature + " { return (int)v; }\n"
        )
    if family == "symbol_version":
        for version in (1, 2):
            (folder / f"version-{version}.map").write_text(
                f"WITNESS_{version} {{ global: entry; }};\n"
            )
    subprocess.run(
        [
            cc,
            f"-std={language_standard(family)}",
            "-shared",
            "-fPIC",
            "-s",
            *compiler_options(family, variant),
            "api.c",
            *probe.flags,
            "-o",
            "libbridge.so",
        ],
        cwd=folder,
        check=True,
    )
    return probe
