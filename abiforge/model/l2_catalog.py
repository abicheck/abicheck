# SPDX-License-Identifier: Apache-2.0
"""Calibration obligations beyond the BREAKING-only Linux L2 checklist.

A kind's default impact, an edit's release verdict and the client's outcome
are three different variables. In particular a compatible advisory can be a
companion of an ABI break. Never infer a hit from the release verdict alone.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from abiforge.checkers.kind_catalog import default_verdict, observable_at
from abiforge.model.config import Config
from abiforge.model.expect import kind_observable
from abiforge.model.l2_checklist import (
    Observation,
    Target,
    audited_kinds,
    check_inventory,
    targets,
)
from abiforge.model.l2_header_trials import TRIALS

# The checker can consume B+H for these kinds, but the specified single-DSO
# comparison lacks some other part of the contract. Keep these in the denominator.
LIMITS = {
    "CHAR_SIGNEDNESS_CHANGED": "The unsigned-char rebuild needs side-specific header flags to establish signedness.",
    "RTTI_FOR_INTERNAL_TYPE": "The internal RTTI edit needs a private source tree to establish ownership.",
    "RUNTIME_NEEDED_UNRESOLVED": "Requires an installation and dependency search, see import_left_unprovided.",
    "SOURCE_DECL_BINARY_SYMBOL_MISMATCH": "The tree_private_declaration_exported edit needs a private declaration.",
    "VISIBILITY_LEAK": "The internal_helper_hidden edit requires this diagnosis only without headers.",
}

# The original surface operators use a source tree. These independent header
# probes add/remove one public declaration or add one undocumented export.
SURFACE = {
    "PUBLIC_SURFACE_GREW": Target("c_core", "func_add", "<surface>"),
    "PUBLIC_SURFACE_SHRANK": Target("c_core", "func_remove", "<surface>"),
    "UNDOCUMENTED_EXPORT_RATIO_INCREASED": Target(
        "c_elf", "source_only_var_export_added", "<surface>"
    ),
}

BINARY_TRIALS = {
    "SECONDARY_DESTRUCTOR_ENTRY_EFFECT_CHANGED": Target(
        "binary", "secondary-destructor-entry-effect", "_ZTV1D"
    ),
}

# A target is a setup and subject, never the first observed finding for a kind.
# Registry obligations additionally require the operator itself to demand the kind.
REGISTRY = {
    "AGGREGATE_INITIALIZATION_LOST": Target(
        "cxx_common", "cxx_aggregate_constructor_added", "cm_cxx_aggregate"
    ),
    "PUBLIC_CONSTANT_FORM_CHANGED": Target(
        "cxx_common",
        "cxx_member_constant_enumerator_to_constexpr",
        "cm_cxx_member_constant_enumerator_to_constexpr::kSize",
    ),
    "TYPE_ACCESS_CHANGED": Target(
        "cxx_common",
        "cxx_nested_struct_became_private",
        "cm_cxx_nested_struct_became_private_c::In",
    ),
    "TYPE_ACCESS_WIDENED": Target(
        "cxx_common",
        "cxx_nested_typedef_became_public",
        "cm_cxx_nested_typedef_became_public_c::In",
    ),
    "PUBLIC_HEADER_ADDED": Target(
        "c_header_files", "header_added_beside", "lh_color.h"
    ),
    "PUBLIC_HEADER_REMOVED": Target(
        "c_header_files", "header_merged_into_another", "lh_text.h"
    ),
    "PUBLIC_INCLUDE_REMOVED": Target(
        "c_header_files", "own_include_dropped", "edit_seed.h"
    ),
    "PUBLIC_MACRO_ADDED": Target("c_constants", "macro_added_beside", "CN_MIN_ITEMS"),
    "PUBLIC_MACRO_EXPANSION_CHANGED": Target(
        "c_constants", "function_macro_factor_changed", "CN_SCALE"
    ),
    "PUBLIC_MACRO_VERSION_CHANGED": Target(
        "c_constants", "macro_release_bumped", "CN_VERSION_MINOR"
    ),
    "USING_DECLARATION_REMOVED": Target(
        "cxx_names", "using_declaration_dropped", "NmUd::g"
    ),
    "NAMESPACE_ALIAS_CHANGED": Target(
        "cxx_names", "namespace_alias_retargeted", "nm_al"
    ),
    "BASE_MEMBER_HIDDEN": Target("cxx_names", "overload_hides_base_member", "NmHd::g"),
    "DELETED_OVERLOAD_ADDED": Target("cxx_names", "deleted_overload_added", "g"),
    "STACK_CANARY_REMOVED": Target(
        "c_elf", "stack_protector_dropped", "__stack_chk_fail"
    ),
    "SYMBOL_VERSION_REQUIRED_ADDED_COMPAT": Target(
        "c_elf", "glibc_older_version_required", "GLIBC_2.3"
    ),
    "SYMBOL_LEAKED_FROM_DEPENDENCY_CHANGED": Target(
        "cxx_more", "std_template_instance_exported", "_ZNSt6vectorIiSaIiEED1Ev"
    ),
    "STDLIB_IMPLEMENTATION_CHANGED": Target(
        "cxx_stdlib", "rebuild_against_libcxx", "__stdlib_implementation"
    ),
    "BASE_CLASS_ACCESS_NARROWED": Target("cxx_more", "base_access_narrowed", "LD3"),
    "CONCEPT_TIGHTENED": Target(
        "cxx_classes", "concept_constraint_added", "clampv(type-param-0 (type-param-0))"
    ),
    "CONSTANT_CHANGED": Target("c_elf", "header_constant_changed", "EDIT_LIMIT"),
    "CONSTANT_REMOVED": Target("c_elf", "header_constant_removed", "EDIT_LIMIT"),
    "CTOR_EXPLICIT_ADDED": Target(
        "cxx_more", "ctor_explicit_added", "__abicheck_ctor__Gadget(long int)"
    ),
    "ENUM_BECAME_SCOPED": Target("cxx_more", "enum_became_scoped", "tone"),
    "ENUM_MEMBER_RENAMED": Target("c_elf", "enum_member_renamed", "level"),
    "EXPERIMENTAL_REMOVED_WITHOUT_REPLACEMENT": Target(
        "cxx_more", "experimental_api_removed", "kx::experimental::kx_g(int)"
    ),
    "FIELD_ACCESS_CHANGED": Target("cxx_more", "field_access_narrowed", "Calc"),
    "FIELD_BECAME_CONST": Target("c_elf", "field_became_const", "flags"),
    "FIELD_LOST_MUTABLE": Target("cxx_more", "field_lost_mutable", "Quals"),
    "FIELD_RENAMED": Target("c_elf", "field_renamed", "flags"),
    "FUNC_BECAME_FINAL": Target("cxx_more", "virtual_became_final", "_ZN3VFn1fEv"),
    "FUNC_RETURN_POINTEE_QUALIFIER_ADDED": Target(
        "c_elf", "return_pointee_const_added", "pref"
    ),
    "FUNC_RETURN_POINTEE_QUALIFIER_CHANGED": Target(
        "c_elf", "return_deep_pointee_const_removed", "cpp"
    ),
    "FUNC_VIRTUAL_NOEXCEPT_ADDED": Target(
        "cxx_more", "virtual_noexcept_added", "_ZN2VN1fEv"
    ),
    "HEADER_ONLY_FUNCTION_PARAMS_CHANGED": Target(
        "c_elf_alt", "header_only_function_params_changed", "hscale"
    ),
    "HIDDEN_FRIEND_REMOVED": Target("cxx_more", "hidden_friend_removed", "_Zeq2EqS_"),
    "INLINE_FUNCTION_REMOVED": Target(
        "cxx_alt", "header_inline_removed", "_ZN4demo6clampiEiii"
    ),
    "MANDATORY_TEMPLATE_PARAM_ADDED": Target(
        "cxx_more", "mandatory_template_param_added", "KMb"
    ),
    "METHOD_ACCESS_CHANGED": Target(
        "cxx_more", "method_access_narrowed", "_ZN4Calc1nEi"
    ),
    "PARAM_DEFAULT_VALUE_REMOVED": Target(
        "cxx_more", "param_default_value_removed", "_Z6shrinkii"
    ),
    "PARAM_POINTEE_QUALIFIER_CHANGED": Target(
        "c_elf", "param_pointee_const_to_volatile", "cread"
    ),
    "REMOVED_CONST_OVERLOAD": Target(
        "cxx_more", "const_overload_removed", "_ZNK4Calc1gEv"
    ),
    "STD_REEXPORT_REMOVED": Target("cxx_more", "std_reexport_dropped", "krx::abs"),
    "TAG_TYPE_RENAMED": Target("cxx_more", "tag_type_renamed", "ktag_a"),
    "TEMPLATE_PARAM_DEFAULT_CHANGED": Target(
        "cxx_classes", "template_default_arg_change", "Buf"
    ),
    "TYPEDEF_REMOVED": Target("c_elf", "typedef_removed", "count_t"),
    "TYPE_BECAME_ABSTRACT": Target("cxx_classes", "virtual_become_pure", "Shape"),
    "TYPE_BECAME_FINAL": Target("cxx_more", "class_became_final", "Widget"),
    "TYPE_REMOVED": Target("c_elf", "record_removed", "ctx"),
    "VAR_ACCESS_CHANGED": Target(
        "cxx_more", "static_member_access_narrowed", "_ZN5Quals5countE"
    ),
    "ABI_SURFACE_EXPLOSION": Target(
        "c_elf", "export_surface_exploded", "__abi_surface"
    ),
    "CET_PROTECTION_IMPROVED": Target("c_elf", "cet_enabled", ".note.gnu.property"),
    "CONSTANT_ADDED": Target("c_elf", "header_constant_added", "EDIT_NEW_LIMIT"),
    "DT_RELR_REMOVED": Target("c_elf_alt", "relr_relocs_unpacked", "DT_RELR"),
    "ENUM_DEPRECATED_ADDED": Target("c_elf", "api_deprecated", "level"),
    "ENUM_DEPRECATED_REMOVED": Target("c_elf", "api_undeprecated", "old_mode"),
    "ENUM_MEMBER_ADDED": Target("c_core", "enum_append_member", "color::ALPHA"),
    "EXECUTABLE_STACK": Target("c_elf", "executable_stack", "PT_GNU_STACK"),
    "EXECUTABLE_STACK_REMOVED": Target(
        "c_elf_alt", "executable_stack_removed", "PT_GNU_STACK"
    ),
    "EXPERIMENTAL_GRADUATED": Target(
        "cxx_more", "experimental_api_graduated", "kx::kx_f(int)"
    ),
    "FIELD_BECAME_MUTABLE": Target("cxx_more", "field_became_mutable", "Calc"),
    "FIELD_DEFAULT_INITIALIZER_CHANGED": Target(
        "cxx_more", "field_default_initializer_changed", "Cfg"
    ),
    "FIELD_DEPRECATED_ADDED": Target("c_elf", "api_deprecated", "num"),
    "FIELD_DEPRECATED_REMOVED": Target("cxx_more", "field_deprecated_removed", "Cfg"),
    "FIELD_LOST_CONST": Target("cxx_more", "field_lost_const", "Quals"),
    "FLEXIBLE_ARRAY_MEMBER_CHANGED": Target("c_elf", "flexible_array_member", "buf"),
    "FUNC_ADDED": Target("c_core", "func_add", "add3"),
    "FUNC_ADDED_ELF_ONLY": Target(
        "cxx_more", "source_only_export_added", "_Z17enp_hidden_helperi"
    ),
    "FUNC_DEPRECATED_ADDED": Target("c_elf", "api_deprecated", "vget"),
    "FUNC_DEPRECATED_REMOVED": Target("c_elf", "api_undeprecated", "old_api"),
    "FUNC_EXPORT_ADDED": Target("c_elf", "declared_exports_defined", "late_f"),
    "FUNC_LOST_INLINE": Target("cxx_more", "inline_function_outlined", "_Z7inl_addii"),
    "FUNC_NOEXCEPT_ADDED": Target(
        "cxx_classes", "method_noexcept_add", "_ZNK5Shape4areaEv"
    ),
    "FUNC_OVERRIDE_SPECIFIER_ADDED": Target(
        "cxx_more", "override_specifier_added", "_ZN7Derived1mEv"
    ),
    "GLIBCXX_DUAL_ABI_FLIP_DETECTED": Target(
        "cxx_alt", "std_string_abi_flipped", "__glibcxx_dual_abi"
    ),
    "HIDDEN_FRIEND_ADDED": Target("cxx_more", "hidden_friend_added", "_Zlt3CmpS_"),
    "IFUNC_INTRODUCED": Target("c_elf", "func_became_ifunc", "wget"),
    "IFUNC_REMOVED": Target("c_elf_alt", "ifunc_removed", "fast"),
    "IMPORTED_SYMBOL_REMOVED": Target("c_elf_alt", "imported_symbol_removed", "getenv"),
    "NEEDED_ADDED": Target("c_elf", "needed_added", "DT_NEEDED"),
    "NEEDED_REMOVED": Target("c_elf", "needed_removed", "DT_NEEDED"),
    "PARAM_BECAME_VA_LIST": Target("c_elf", "param_became_va_list", "vlog"),
    "PARAM_DEFAULT_VALUE_ADDED": Target(
        "cxx_more", "default_argument_added", "_Z4picki"
    ),
    "PARAM_DEFAULT_VALUE_CHANGED": Target(
        "cxx_more", "param_default_value_changed", "_Z4tuneii"
    ),
    "PARAM_LOST_VA_LIST": Target("c_elf", "param_lost_va_list", "vlog2"),
    "PARAM_RESTRICT_CHANGED": Target(
        "cxx_more", "param_restrict_removed", "_Z4fillPii"
    ),
    "RPATH_CHANGED": Target("c_elf", "rpath_added", "DT_RPATH"),
    "RUNPATH_CHANGED": Target("c_elf", "runpath_added", "DT_RUNPATH"),
    "SONAME_BUMP_RECOMMENDED": Target("c_core", "struct_append_field", "DT_SONAME"),
    "SONAME_BUMP_UNNECESSARY": Target("c_elf", "soname_changed", "DT_SONAME"),
    "SONAME_MISSING": Target("c_elf_alt", "soname_added", "DT_SONAME"),
    "SOURCE_LEVEL_KIND_CHANGED": Target("cxx_more", "struct_became_class", "KSK"),
    "STATIC_TLS_REMOVED": Target("c_elf_alt", "static_tls_removed", "DF_STATIC_TLS"),
    "SYMBOL_BINDING_CHANGED": Target("c_elf", "func_became_weak", "vget"),
    "SYMBOL_BINDING_STRENGTHENED": Target("c_elf", "weak_became_global", "soft"),
    "SYMBOL_ELF_VISIBILITY_CHANGED": Target(
        "c_elf", "tls_export_became_protected", "t_slot"
    ),
    "SYMBOL_VERSION_DEFINED_ADDED": Target(
        "c_elf", "version_node_added_for_new_symbol", "LIBEDIT_1.1"
    ),
    "SYMBOL_VERSION_REQUIRED_REMOVED": Target(
        "c_elf_alt", "glibc_version_requirement_dropped", "GLIBC_2.25"
    ),
    "TEXT_RELOCATION_REMOVED": Target(
        "c_elf_alt", "text_relocation_removed", "DF_TEXTREL"
    ),
    "TYPEDEF_ADDED": Target("cxx_more", "typedef_added", "TdNew"),
    "TYPEDEF_VERSION_SENTINEL": Target(
        "cxx_more", "version_sentinel_typedef_bumped", "kfoo_version_1_2_3"
    ),
    "TYPE_ADDED": Target("c_elf", "record_added", "pt"),
    "TYPE_DEPRECATED_ADDED": Target("c_elf", "api_deprecated", "flags"),
    "TYPE_DEPRECATED_REMOVED": Target("c_elf", "api_undeprecated", "legacy"),
    "TYPE_FIELD_ADDED_COMPATIBLE": Target(
        "cxx_more", "field_added_in_tail_padding", "FC"
    ),
    "TYPE_LOST_ABSTRACT": Target("cxx_more", "type_lost_abstract", "Shape"),
    "TYPE_BECAME_OPAQUE": Target("c_elf", "record_became_opaque", "ctx"),
    "UNION_FIELD_ADDED": Target("c_elf", "union_member_added", "num"),
    "UNION_FIRST_MEMBER_CHANGED": Target(
        "c_ctypes", "union_alternatives_swapped", "ct_word"
    ),
    "UNRESOLVED_EXPORT_RATIO_INCREASED": Target(
        "cxx_tmpl", "undeclared_template_instantiation_added", "<surface>"
    ),
    "UNSPECIFIED_RETURN_NOW_NAMED": Target(
        "cxx_more", "deduced_lambda_return_named", "kmake()"
    ),
    "USED_RESERVED_FIELD": Target("cxx_more", "reserved_field_used", "KRS"),
    "VAR_ACCESS_WIDENED": Target(
        "cxx_more", "static_member_access_widened", "_ZN3Cfg5totalE"
    ),
    "VAR_ADDED": Target("c_elf", "object_added", "g_new"),
    "VAR_ADDED_ELF_ONLY": Target(
        "c_elf", "source_only_var_export_added", "g_source_only"
    ),
    "VAR_DEPRECATED_ADDED": Target("c_elf", "api_deprecated", "g_obj"),
    "VAR_DEPRECATED_REMOVED": Target("c_elf", "api_undeprecated", "g_old"),
    "VAR_EXPORT_ADDED": Target("c_elf", "declared_exports_defined", "g_late"),
    "VAR_VALUE_CHANGED": Target("c_elf", "const_object_value_changed", "g_k"),
    "VERSION_SCRIPT_MISSING": Target(
        "c_elf", "version_script_dropped", "<version-script>"
    ),
    "ABI_EQUIVALENT_TYPE_CHANGED": Target(
        "cxx_more", "field_retyped_abi_equivalent", "KAE"
    ),
    "ALLOCATOR_REPLACEMENT_ADDED": Target(
        "cxx_more", "allocator_replacement_added", "<global-allocator>"
    ),
    "ALLOCATOR_REPLACEMENT_REMOVED": Target(
        "cxx_alt", "allocator_replacement_removed", "<global-allocator>"
    ),
    "BIND_NOW_DISABLED": Target(
        "c_elf_alt", "bind_now_dropped_without_relro", "DT_BIND_NOW"
    ),
    "CET_PROTECTION_WEAKENED": Target("c_elf", "cet_disabled", ".note.gnu.property"),
    "CONCEPT_CONSTRAINT_CHANGED": Target(
        "cxx_classes", "concept_constraint_relaxed", "reqv(type-param-0 (type-param-0))"
    ),
    "CPU_DISPATCH_ISA_DROPPED": Target(
        "cxx_more", "cpu_dispatch_variants_dropped", "<isa:avx2>"
    ),
    "CTOR_EXPLICIT_REMOVED": Target(
        "cxx_more", "ctor_explicit_removed", "__abicheck_ctor__Widget(int)"
    ),
    "CTOR_OVERLOAD_AMBIGUITY_RISK": Target(
        "cxx_more", "converting_ctor_overload_added", "__abicheck_ctor__CO(long int)"
    ),
    "DT_RELR_INTRODUCED": Target("c_elf", "relr_packed_relocs", "DT_RELR"),
    "DYNAMIC_LOADING_FLAGS_CHANGED": Target("c_elf", "nodelete_flag", "DT_FLAGS_1"),
    "ELF_INIT_FINI_CHANGED": Target("c_elf", "init_fini_dropped", "DT_INIT"),
    "ENUM_LAST_MEMBER_VALUE_CHANGED": Target(
        "c_elf", "enum_sentinel_moved", "level::LEVEL_LAST"
    ),
    "ENUM_LOST_SCOPED": Target("cxx_more", "enum_lost_scoped", "shade"),
    "EXPORTED_NOT_PUBLIC": Target("c_elf", "exported_but_undeclared", "wget"),
    "EXPORTED_OBJECT_ALIGNMENT_REDUCED": Target(
        "c_elf", "object_alignment_reduced", "g_al"
    ),
    "FIELD_BECAME_VOLATILE": Target("c_elf", "field_became_volatile", "flags"),
    "FIELD_DEFAULT_INITIALIZER_REMOVED": Target(
        "cxx_more", "field_default_initializer_removed", "Cfg"
    ),
    "FIELD_LOST_VOLATILE": Target("cxx_more", "field_lost_volatile", "Quals"),
    "FORTIFY_SOURCE_WEAKENED": Target(
        "c_elf_alt", "fortified_call_dropped", "_FORTIFY_SOURCE"
    ),
    "FUNC_BECAME_INLINE": Target(
        "cxx_classes", "func_out_of_line_to_inline", "_Z5twicei"
    ),
    "FUNC_CONTRACT_ATTRIBUTE_ADDED": Target(
        "c_elf", "func_contract_attribute_added", "put"
    ),
    "FUNC_CONTRACT_ATTRIBUTE_REMOVED": Target(
        "c_elf", "func_contract_attribute_removed", "dupc"
    ),
    "FUNC_EXCEPTION_SPEC_CHANGED": Target(
        "cxx_more", "func_exception_spec_widened", "_Z7throweri"
    ),
    "FUNC_LOST_FINAL": Target("cxx_more", "virtual_lost_final", "_ZN3VUf1fEv"),
    "FUNC_NOEXCEPT_REMOVED": Target(
        "cxx_more", "member_noexcept_removed", "_ZN4Calc4safeEv"
    ),
    "FUNC_OVERRIDE_SPECIFIER_REMOVED": Target(
        "cxx_more", "override_specifier_removed", "_ZN4ODer1hEv"
    ),
    "FUNC_RETURN_COVARIANT_NARROWED": Target(
        "cxx_more", "override_return_became_covariant", "_ZN3VCD5cloneEv"
    ),
    "FUNC_RETURN_POINTEE_QUALIFIER_REMOVED": Target(
        "c_elf", "return_pointee_const_removed", "cref"
    ),
    "FUNC_VISIBILITY_PROTECTED_CHANGED": Target(
        "c_elf", "func_became_protected", "vget"
    ),
    "HASH_STYLE_REMOVED": Target("c_elf", "gnu_hash_dropped", ".gnu.hash"),
    "IMPORTED_SYMBOL_ADDED": Target("c_elf", "imported_symbol_added", "getenv"),
    "LAYOUT_BUILD_CONFIG_UNVERIFIED": Target(
        "cxx_more", "field_added_in_tail_padding", "FC"
    ),
    "NEEDED_ORDER_CHANGED": Target("c_elf", "needed_reordered", "DT_NEEDED"),
    "OVERLOAD_ADDED": Target("cxx_more", "overload_added", "_Z4picki"),
    "OVERLOAD_AMBIGUITY_INTRODUCED": Target(
        "cxx_more", "converting_ctor_overload_added", "__abicheck_ctor__CO(long int)"
    ),
    "OVERLOAD_SET_REROUTED": Target("cxx_more", "overload_retyped", "kput"),
    "PARAM_POINTEE_QUALIFIER_ADDED": Target(
        "c_elf", "param_pointee_const_added", "pread_int"
    ),
    "PARAM_RENAMED": Target("c_core", "param_rename_header_only", "add_ints"),
    "PARAM_RESTRICT_ADDED": Target("c_elf", "param_restrict_added", "pread_int"),
    "POLYMORPHIC_TYPE_NON_VIRTUAL_DTOR": Target(
        "cxx_more", "polymorphic_type_added_without_virtual_dtor", "KPn"
    ),
    "PROTECTED_VISIBILITY_CHANGED": Target("c_elf", "object_became_protected", "g_obj"),
    "PUBLIC_API_EXPOSES_STL_BY_VALUE": Target(
        "cxx_more", "stl_by_value_api_added", "kstl_len"
    ),
    "PUBLIC_NOT_EXPORTED": Target("c_elf", "declared_but_not_exported", "edit_missing"),
    "RELRO_WEAKENED": Target("c_elf", "relro_disabled", "GNU_RELRO"),
    "RPATH_TYPE_CHANGED": Target("c_elf_alt", "rpath_became_runpath", "DT_RUNPATH"),
    "RUNTIME_FLOOR_RAISED": Target("c_elf", "glibc_floor_raised", "libc.so.6:GLIBC"),
    "SONAME_CHANGED": Target("c_elf", "soname_changed", "DT_SONAME"),
    "STANDARD_LAYOUT_LOST": Target("cxx_more", "record_lost_standard_layout", "LSL"),
    "STATIC_TLS_INTRODUCED": Target("c_elf", "tls_initial_exec", "DF_STATIC_TLS"),
    "SYMBOLIC_BINDING_MODE_CHANGED": Target("c_elf", "symbolic_binding", "DT_SYMBOLIC"),
    "SYMBOL_BINDING_BECAME_UNIQUE": Target(
        "cxx_more", "gnu_unique_static_added", "_ZZ8edit_ctrvE1n"
    ),
    "SYMBOL_BINDING_LOST_UNIQUE": Target(
        "cxx_alt", "gnu_unique_disabled", "_ZZ12uniq_countervE1n"
    ),
    "SYMBOL_VERSION_ALIAS_CHANGED": Target(
        "c_elf", "symbol_moved_version_node_keeping_alias", "wget"
    ),
    "SYMBOL_VERSION_REQUIRED_ADDED": Target(
        "c_elf", "glibc_version_required_added", "GLIBC_2.25"
    ),
    "TAIL_PADDING_REUSE_CHANGED": Target(
        "cxx_more", "nonpod_field_added_in_tail_padding", "KTP"
    ),
    "TEXT_RELOCATION_INTRODUCED": Target(
        "c_elf", "text_relocation_introduced", "DF_TEXTREL"
    ),
    "TYPE_LOST_FINAL": Target("cxx_more", "class_lost_final", "Sealed"),
    "UNNAMED_TYPE_IN_PUBLIC_ABI": Target(
        "cxx_more", "unnamed_type_api_added", "_Z9kanon_usePN3KAnUt_E"
    ),
    "UNVERSIONED_EXPORTED_SYMBOL": Target(
        "c_elf", "unversioned_export_added", "edit_unv"
    ),
    "VERSIONED_SYMBOL_SCHEME_DETECTED": Target(
        "c_elf_alt", "api_version_suffix_bumped", "<library>"
    ),
    "VTABLE_SYMBOL_IDENTITY_CHANGED": Target(
        "cxx_more", "class_rtti_became_protected", "_ZTS4Base"
    ),
    "WRITABLE_EXECUTABLE_SEGMENT": Target(
        "c_elf", "writable_executable_segment", "PT_LOAD"
    ),
    "X86_ISA_BASELINE_RAISED": Target(
        "c_elf", "x86_isa_level_raised", ".note.gnu.property"
    ),
}


def subject_for(target: Target, backend: str) -> str:
    # CastXML identifies these constructors with a synthetic declaration key.
    # Clang instead exposes the Itanium complete-object constructor (C1).
    if backend == "clang":
        return {
            "__abicheck_ctor__Gadget(long int)": "_ZN6GadgetC1El",
            "__abicheck_ctor__Widget(int)": "_ZN6WidgetC1Ei",
            "__abicheck_ctor__CO(long int)": "_ZN2COC1El",
        }.get(target.symbol, target.symbol)
    return target.symbol


def inventory(c: Config, cxx: Config) -> dict[str, Target | None]:
    """Check a disjoint, exhaustive partition before selecting any samples."""
    for cfg in (c, cxx):
        if cfg.evidence_set.atoms != {"B", "H"} or cfg.follow_deps:
            raise ValueError(
                "requires a stripped B+H profile without dependency closure"
            )
    check_inventory(c, cxx)
    scope = {
        k
        for k in audited_kinds() | TRIALS.keys()
        if observable_at(k) and (kind_observable(k, c) or kind_observable(k, cxx))
    }
    entries: dict[str, Target | None] = {}
    for group in (
        targets(),
        REGISTRY,
        SURFACE,
        BINARY_TRIALS,
        {k: Target("header", k, trial.symbol) for k, trial in TRIALS.items()},
        dict.fromkeys(LIMITS),
    ):
        if overlap := entries.keys() & group.keys():
            raise ValueError(f"repeated Linux L2 entries: {sorted(overlap)}")
        entries.update(group)
    if entries.keys() != scope:
        raise ValueError(
            f"Linux L2 catalog drift: missing {sorted(scope - entries.keys())}, "
            f"stale {sorted(entries.keys() - scope)}"
        )
    return entries


def counts(rows: dict[str, dict[str, Any]]) -> dict[str, dict[str, int]]:
    by_impact: dict[str, Counter[str]] = {}
    for row in rows.values():
        by_impact.setdefault(row["impact"], Counter())[row["status"]] += 1
    return {key: dict(value) for key, value in by_impact.items()}


def assess(
    kind: str, subject: str, positive: Observation, control: Observation
) -> tuple[str, str]:
    """Charge an existing baseline warning only when it names the target."""
    if control.verdict not in {"NO_CHANGE", "COMPATIBLE", "COMPATIBLE_WITH_RISK"}:
        return "failed", f"blocking or refused control: {control.verdict}"
    if any(f.impact in {"BREAKING", "API_BREAK"} for f in control.findings):
        return "failed", "blocking control finding"
    if (kind, subject) in control.identities:
        return "failed", "targeted finding on private rebuild"
    if positive.verdict not in {
        "NO_CHANGE",
        "COMPATIBLE",
        "COMPATIBLE_WITH_RISK",
        "API_BREAK",
        "BREAKING",
    }:
        return "failed", "checker refused paired inputs"
    hits = [f for f in positive.findings if (f.kind, f.symbol) == (kind, subject)]
    if not hits:
        if any(f.kind == kind for f in positive.findings):
            return "failed", "wrong subject"
        if other := ALTERNATIVES.get(kind):
            if (other, subject) in control.identities:
                return "failed", "alternative on private rebuild"
            related = [
                f for f in positive.findings if (f.kind, f.symbol) == (other, subject)
            ]
            if related:
                if any(
                    f.impact != default_verdict(other) for f in related
                ) or positive.verdict != default_verdict(other):
                    return "failed", "incorrect alternative impact"
                return "alternative", other
        if positive.verdict in {"BREAKING", "API_BREAK"}:
            return "failed", "unexpected blocking diagnostic"
        # Non-operator header experiments can expose missing capability. Keep
        # those observations separate from verified diagnoses and regressions.
        return "missing", "target diagnostic absent"
    expected = default_verdict(kind)
    if kind == "CPU_DISPATCH_ISA_DROPPED":
        expected = "BREAKING"  # the edit removes the last AVX2 variant
    if kind == "SYMBOL_LEAKED_FROM_DEPENDENCY_CHANGED":
        # This case adds an export from libstdc++, a compatible addition.
        expected = "COMPATIBLE"
    if kind in TRIALS and positive.verdict != expected:
        return "failed", f"wrong trial verdict, expected {expected}"
    if any(f.impact != expected for f in hits):
        return "failed", f"wrong impact, expected {expected}"
    return "matched", ""


# The header and consumer are independently exercised even where the two
# snapshot producers cannot currently expose the requested distinction.
GAPS = frozenset(
    {
        "TEMPLATE_BODY_CHANGED",
        "VARIABLE_TEMPLATE_PATTERN_CHANGED",
    }
)
CASTXML_GAPS = frozenset({"UNINSTANTIATED_TEMPLATE_REMOVED"})
ALTERNATIVES = {
    "CONSTEXPR_VALUE_CHANGED": "CONSTANT_CHANGED",
    "PUBLIC_TYPEDEF_TARGET_CHANGED": "TYPEDEF_BASE_CHANGED",
    "UNINSTANTIATED_TEMPLATE_REMOVED": "INLINE_FUNCTION_REMOVED",
}
