# SPDX-License-Identifier: Apache-2.0
"""C ABI obligations for L2 on native glibc Linux, SysV AMD64 LP64.

The ABI references describe the contract. A mapped family is a witness for
part of an obligation. Pending subcases keep that distinction visible until
there are executable tests for them too.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Obligation:
    reference: str
    families: tuple[str, ...]
    pending: tuple[str, ...]


OBLIGATIONS = {
    "scalar_representation": Obligation(
        "AMD64 psABI 3.1.2 and 3.2.3, C23 6.2.5 and 6.7.2",
        (
            "scalar_return",
            "signed_short_argument",
            "signed_short_return",
            "c23_bool_return",
            "scalar_complex",
            "long_double",
            "long_double_option",
            "long_double_binary128_option",
            "complex_long_double_option",
            "long_double_object_format",
            "complex_long_double_field_format",
            "complex_long_double_binary128_option",
            "float128_typedef",
            "bit_precise",
            "bit_precise_eightbytes",
            "bit_precise_same_storage",
            "vector",
            "avx_vector_parameter",
            "avx_vector_ms_abi_parameter",
            "avx_vector_aggregate_parameter",
            "avx_vector_aggregate_return",
            "avx_vector_nested_aggregate_parameter",
            "avx_vector_nested_aggregate_return",
            "avx_vector_mixed_aggregate",
            "avx_vector_last_register",
            "avx_vector_exhausted",
            "avx512_vector_return",
            "gcc_vector_target_option",
            "gcc_decimal32",
            "gcc_decimal64",
            "gcc_decimal128",
            "enum_width",
            "short_enums_option",
            "plain_char_parameter_option",
            "plain_char_return_option",
            "plain_char_alias_option",
            "plain_char_object_option",
            "plain_char_field_option",
            "plain_char_array_option",
            "plain_char_callback_option",
            "plain_char_inline_callback_result",
            "plain_char_callback_array_option",
            "explicit_char_array_option",
            "plain_char_unreachable_field",
            "explicit_char_option",
            "c23_fixed_enum",
        ),
        (
            "Integer extension at the remaining widths and narrow integer bit-field boundaries",
            "Bit-precise integers in mixed aggregates and variadic calls",
            "Extended floating-point array and callback elements and by-value aggregate transport",
            "Wide-vector arrays and unions and other ISA interactions with non-default calling conventions",
        ),
    ),
    "aggregate_representation": Obligation(
        "AMD64 psABI 3.1.2, C23 6.7.2.1",
        (
            "bit_field",
            "zero_width_bit_field",
            "straddling_bit_field",
            "packed",
            "pack_struct_option",
            "pack_enum_options",
            "union",
            "flexible_array",
            "flexible_matrix",
            "flexible_callback",
            "renamed_flexible_callback",
        ),
        (
            "Allocation-unit changes across signedness and base-type boundaries",
            "Nested aggregate padding and over-alignment",
            "Anonymous members and recursive declaration reachability",
        ),
    ),
    "declarator_types": Obligation(
        "C23 6.7.3–6.7.6",
        (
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
            "array_parameter",
            "array_return",
            "atomic",
            "atomic_record_field",
        ),
        (
            "Expression-derived function pointers and array pointers in parameter, object and nested declarators",
            "Nested fields, qualifiers and typeof declarators, including variable length arrays",
            "Atomic object representation and alignment across scalar and aggregate sizes",
        ),
    ),
    "calling_conventions": Obligation(
        "AMD64 psABI 3.2.2 and 3.2.3, GCC x86 Function Attributes",
        (
            "callback_object",
            "callback_parameter",
            "callback_return",
            "aggregate_argument",
            "aggregate_return",
            "aggregate_argument_class",
            "aggregate_return_class",
            "aggregate_register_exhaustion",
            "avx_vector_mixed_bank_available",
            "avx_vector_mixed_bank_rollback",
            "avx_vector_mixed_bank_sret",
            "avx_vector_after_x87",
            "avx_vector_target_return",
            "avx512_vector_target_return",
            "avx_vector_target_parameter",
            "avx_vector_target_aggregate_return",
            "avx_vector_target_aggregate_sret",
            "avx_vector_complex_prefix",
            "avx_vector_complex_exhausted",
            "avx_vector_extended_prefix",
        ),
        (
            "SSE and integer register-bank boundaries, mixed and memory-class returns",
            "Stack alignment and argument placement after spills",
            "Interactions of calling-convention and target-ISA options with packing",
            "Source-only signature edits with a preserved binary call (ADR-094)",
        ),
    ),
    "variadic_calls": Obligation(
        "AMD64 psABI 3.5.7, C23 6.5.2.2 and 7.16",
        (
            "variadic",
            "variadic_register_save",
            "old_style_parameter",
            "c23_variadic_promotions",
            "avx_vector_named_variadic",
            "avx_vector_unnamed_variadic",
            "avx_vector_overflow_32",
            "avx_vector_overflow_64",
        ),
        (
            "Default argument promotions for bit-fields, bit-precise integers and extended floating-point types",
            "Variadic overflow for over-aligned aggregates and indirect va_list forwarding",
        ),
    ),
    "objects_and_tls": Obligation(
        "AMD64 psABI 3.1.2 and 10.3, ELF gABI Symbol Table",
        (
            "array_object",
            "object_alignment",
            "tls",
            "tls_model",
            "tls_desc",
            "tls_symbol_kind",
        ),
        (
            "Alignment for nested arrays and vector objects",
            "Exported TLS object alignment changes",
        ),
    ),
    "loader_binding": Obligation(
        "ELF gABI Symbol Table and Dynamic Linking, GNU ld VERSION",
        ("symbol_version", "visibility", "ifunc", "weak_binding"),
        (
            "Interposition with multiple providers and symbol kind changes",
            "Aliases, resolver selection and version-default changes",
        ),
    ),
    "dependency_boundary": Obligation(
        "ELF gABI Dynamic Linking, C23 6.2.2 and 6.2.7",
        (
            "dependency_record",
            "dependency_version",
            "dependency_weak_version",
            "dependency_version_interpose",
            "dependency_weak_version_interpose",
            "dependency_unversioned",
            "dependency_weak_unversioned",
            "dependency_interpose",
            "dependency_needed",
            "go_bridge",
            "fortran_bridge",
            "fortran_descriptor",
            "rust_bridge",
        ),
        (
            "Provider resolution with multiple SONAME aliases and versioned or weak interposition across the closure",
            "Validate additional producer-generated C contracts against the exported ABI",
        ),
    ),
}
