"""tests/test_changekind_completeness.py — Ensure every ChangeKind has unit test coverage.

This file:
1. A meta-test that asserts every ChangeKind member is asserted in at least one test.
2. Unit tests for ChangeKinds that previously lacked assertion coverage:
   - SYMBOL_BINDING_STRENGTHENED  (WEAK→GLOBAL: compatible)
   - VAR_ACCESS_WIDENED           (private→public: compatible)
   - TYPE_VTABLE_CHANGED          (vtable layout change: breaking)
3. TypedefToFunction gap test      (function-pointer typedef signature change)
"""

from __future__ import annotations

from abicheck.checker import ChangeKind, DiffResult, Verdict, compare
from abicheck.elf_metadata import ElfMetadata, ElfSymbol, SymbolBinding, SymbolType
from abicheck.macho_metadata import MachoMetadata
from abicheck.model import (
    AbiSnapshot,
    AccessLevel,
    Function,
    RecordType,
    Variable,
    Visibility,
)

# ── Meta-test: every ChangeKind member must appear in at least one test ──────

# Manually maintained set of ChangeKind members that are asserted somewhere in
# the test suite.  When a new member is added to the enum, this set (and a
# corresponding scenario) must be updated – the meta-test below will fail
# until that happens.
ASSERTED_CHANGE_KINDS: set[ChangeKind] = {
    # tests/test_abiforge_c_contract_evidence.py
    ChangeKind.SOURCE_VARIADIC_READ_TYPE_CHANGED,
    # tests/test_c_client_contracts.py
    ChangeKind.SOURCE_PARAMETER_EFFECT_CHANGED,
    ChangeKind.SOURCE_SCALAR_HISTORY_RETURN_CHANGED,
    # tests/test_sysv_cxx_member_pointers.py
    ChangeKind.SOURCE_MEMBER_POINTER_TARGET_CHANGED,
    # tests/test_module_cxx_exports.py
    ChangeKind.MODULE_EXPORT_REMOVED,
    # tests/test_source_names_integration.py
    ChangeKind.USING_DECLARATION_REMOVED,
    ChangeKind.NAMESPACE_ALIAS_CHANGED,
    ChangeKind.BASE_MEMBER_HIDDEN,
    ChangeKind.DELETED_OVERLOAD_ADDED,
    ChangeKind.ENUM_UNDERLYING_SIGNEDNESS_CHANGED,
    ChangeKind.TLS_CONSTANT_INITIALIZATION_LOST,
    # tests/test_cxx_abi_rules_integration.py
    ChangeKind.ARRAY_COOKIE_CHANGED,
    # tests/test_fortran_module.py
    ChangeKind.FORTRAN_MODULE_NAME_ADDED,
    ChangeKind.FORTRAN_MODULE_NAME_REMOVED,
    ChangeKind.FORTRAN_MODULE_PROCEDURE_CHANGED,
    ChangeKind.FORTRAN_MODULE_RECORD_COMPONENTS_CHANGED,
    ChangeKind.FORTRAN_MODULE_GENERIC_MEMBERS_CHANGED,
    # Exercised by test_castxml_source_contract_use.py.
    ChangeKind.CTOR_EXPLICIT_CONDITION_CHANGED,
    ChangeKind.VARIABLE_TEMPLATE_PATTERN_CHANGED,
    ChangeKind.MODULE_DECLARATION_VISIBILITY_CHANGED,
    # tests/test_unclassified_surface_change.py
    ChangeKind.UNCLASSIFIED_SURFACE_CHANGE,
    # tests/test_access_widened_kinds.py
    ChangeKind.FIELD_ACCESS_WIDENED,
    # tests/unit/compare/test_source_scopes.py
    ChangeKind.TYPE_ACCESS_CHANGED,
    ChangeKind.TYPE_ACCESS_WIDENED,
    ChangeKind.METHOD_ACCESS_WIDENED,
    # tests/test_runtime_requirements.py
    ChangeKind.SANITIZER_RUNTIME_REQUIRED,
    ChangeKind.IMPORTED_SYMBOL_UNPROVIDED,
    ChangeKind.RUNTIME_NEEDED_UNRESOLVED,
    # tests/test_concept_constraint_direction.py
    ChangeKind.CONCEPT_CONSTRAINT_CHANGED,
    # tests/test_concept_constraints_l2.py
    ChangeKind.CONCEPT_REMOVED,
    ChangeKind.CONCEPT_ADDED,
    # tests/test_template_declarations_integration.py
    ChangeKind.CLASS_TEMPLATE_SPECIALIZATION_CHANGED,
    ChangeKind.FUNCTION_TEMPLATE_SPECIALIZATION_ADDED,
    ChangeKind.INITIALIZER_LIST_CONSTRUCTOR_ADDED,
    ChangeKind.TEMPLATE_PARAMETER_LIST_CHANGED,
    ChangeKind.STATIC_ASSERT_CHANGED,
    # tests/test_asm_label_linkage.py
    ChangeKind.SYMBOL_REBOUND,
    # tests/test_deduction_guides_cli.py
    ChangeKind.DEDUCTION_GUIDE_SET_CHANGED,
    # tests/test_header_only_params_regrade.py
    ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
    ChangeKind.ABI_EQUIVALENT_TYPE_CHANGED,
    # tests/test_covariant_return_and_override_slots.py
    ChangeKind.FUNC_RETURN_COVARIANT_NARROWED,
    ChangeKind.ABI_RELEVANT_BUILD_FLAG_CHANGED,
    ChangeKind.ANON_FIELD_CHANGED,
    ChangeKind.BASE_CLASS_POSITION_CHANGED,
    ChangeKind.BUILD_CONTEXT_CHANGED,
    ChangeKind.BASE_CLASS_VIRTUAL_CHANGED,
    ChangeKind.BASE_CLASS_ACCESS_NARROWED,
    ChangeKind.CALLING_CONVENTION_CHANGED,
    ChangeKind.COMMON_SYMBOL_RISK,
    ChangeKind.CONSTANT_ADDED,
    ChangeKind.CONSTANT_CHANGED,
    ChangeKind.CONSTANT_REMOVED,
    ChangeKind.DWARF_INFO_MISSING,
    ChangeKind.EVIDENCE_COVERAGE_ASYMMETRIC,
    ChangeKind.EVIDENCE_REQUIRED_MISSING,
    # exercised by tests/test_versioned_symbol_scheme.py (P08 advisory recogniser)
    ChangeKind.VERSIONED_SYMBOL_SCHEME_DETECTED,
    # exercised by tests/test_reachability_aware_suppression.py (ADR-044 D4)
    ChangeKind.SUPPRESSION_WOULD_HIDE_PUBLIC_BREAK,
    # exercised by tests/test_reachability_state.py (impact-analysis-layer P0)
    ChangeKind.SUPPRESSION_REACHABILITY_UNKNOWN,
    # exercised by tests/test_graph_coverage_suppression.py (unreachable-only gate)
    ChangeKind.GRAPH_COVERAGE_INSUFFICIENT_FOR_SUPPRESSION,
    # exercised by tests/test_internal_leak.py and
    # tests/test_reachability_aware_suppression.py (ADR-044 P1 items 1-2)
    ChangeKind.INTERNAL_SYMBOL_REQUIRED_BY_PUBLIC_API,
    ChangeKind.ENUM_LAST_MEMBER_VALUE_CHANGED,
    ChangeKind.ENUM_MEMBER_ADDED,
    ChangeKind.ENUM_MEMBER_REMOVED,
    ChangeKind.ENUM_MEMBER_RENAMED,
    ChangeKind.ENUM_MEMBER_VALUE_CHANGED,
    ChangeKind.ENUM_UNDERLYING_SIZE_CHANGED,
    ChangeKind.EXCEPTIONS_MODE_CHANGED,
    ChangeKind.RTTI_MODE_CHANGED,
    ChangeKind.TLS_MODEL_CHANGED,
    ChangeKind.THREADSAFE_STATICS_MODE_CHANGED,
    # L3 layout/codegen flag flips — exercised in tests/test_l3l4l5_new_kinds.py.
    ChangeKind.ENUM_SIZE_FLAG_CHANGED,
    ChangeKind.BUILD_CONFIG_LAYOUT_HAZARD,  # tests/test_knowledge_hazards.py
    ChangeKind.STRUCT_PACKING_MODE_CHANGED,
    ChangeKind.LTO_MODE_CHANGED,
    ChangeKind.CHAR_SIGNEDNESS_CHANGED,
    ChangeKind.WHOLE_PROGRAM_VTABLES_MODE_CHANGED,
    ChangeKind.SANITIZER_MODE_CHANGED,
    ChangeKind.FLOAT_ABI_CHANGED,
    ChangeKind.STDLIB_DEBUG_MODE_CHANGED,
    ChangeKind.STRUCT_RETURN_CONVENTION_CHANGED,
    ChangeKind.FIELD_ACCESS_CHANGED,
    ChangeKind.FIELD_BECAME_CONST,
    ChangeKind.FIELD_BECAME_MUTABLE,
    ChangeKind.FIELD_BECAME_VOLATILE,
    ChangeKind.FIELD_BITFIELD_CHANGED,
    ChangeKind.FIELD_LOST_CONST,
    ChangeKind.FIELD_LOST_MUTABLE,
    ChangeKind.FIELD_LOST_VOLATILE,
    ChangeKind.FIELD_POINTEE_QUALIFIER_CHANGED,
    ChangeKind.FIELD_RENAMED,
    ChangeKind.AGGREGATE_DESIGNATOR_ORDER_CHANGED,  # test_aggregate_designators.py
    ChangeKind.CLASS_TEMPLATE_FRIEND_REMOVED,  # test_friend_template_grants.py
    ChangeKind.MODULE_REEXPORT_ADDED,  # test_module_reexports.py
    ChangeKind.MODULE_REEXPORT_REMOVED,
    ChangeKind.FUNC_ADDED,
    ChangeKind.FUNC_ADDED_ELF_ONLY,
    # tests/test_surface_fact_split.py::TestExportGainedIsRecordedNotDropped
    # asserts this kind's finding, its compatible verdict, and that it is the
    # thing reported where the pre-split run reported FUNC_ADDED.
    ChangeKind.FUNC_EXPORT_ADDED,
    ChangeKind.FUNC_CV_CHANGED,
    ChangeKind.FUNC_DELETED,
    ChangeKind.FUNC_NOEXCEPT_ADDED,
    ChangeKind.FUNC_CONSTEXPR_REMOVED,  # test_function_constexpr.py
    ChangeKind.FUNC_BECAME_CONSTEVAL,  # test_header_only_comparison.py
    ChangeKind.FUNC_NOEXCEPT_REMOVED,
    # tests/test_noexcept_header_backends.py: a virtual gaining noexcept.
    ChangeKind.FUNC_VIRTUAL_NOEXCEPT_ADDED,
    ChangeKind.FUNC_PARAMS_CHANGED,
    ChangeKind.FUNC_PURE_VIRTUAL_ADDED,
    ChangeKind.FUNC_REMOVED,
    ChangeKind.FUNC_REMOVED_ELF_ONLY,
    ChangeKind.FUNC_RETURN_CHANGED,
    ChangeKind.FUNC_STATIC_CHANGED,
    ChangeKind.FUNC_VIRTUAL_ADDED,
    ChangeKind.FUNC_VIRTUAL_BECAME_PURE,
    ChangeKind.FUNC_VIRTUAL_REMOVED,
    ChangeKind.FUNC_VISIBILITY_CHANGED,
    ChangeKind.GENERATED_FILE_DEPENDENCY_UNSTABLE,
    ChangeKind.HEADER_PARSE_CONTEXT_DRIFT,
    ChangeKind.IFUNC_INTRODUCED,
    ChangeKind.IFUNC_REMOVED,
    ChangeKind.LINK_EXPORT_POLICY_CHANGED,
    # Source ABI replay (ADR-030 D6) — exercised in tests/test_source_abi.py.
    ChangeKind.PUBLIC_MACRO_VALUE_CHANGED,
    ChangeKind.PUBLIC_CONSTANT_FORM_CHANGED,  # test_header_only_comparison.py
    ChangeKind.DEFAULT_ARGUMENT_CHANGED,
    ChangeKind.INLINE_BODY_CHANGED,
    ChangeKind.CONSTEXPR_VALUE_CHANGED,
    ChangeKind.TEMPLATE_BODY_CHANGED,
    ChangeKind.UNINSTANTIATED_TEMPLATE_REMOVED,
    ChangeKind.SOURCE_DECL_BINARY_SYMBOL_MISMATCH,
    ChangeKind.SOURCE_BINARY_PROVENANCE_MISMATCH,
    ChangeKind.ODR_SOURCE_CONFLICT,
    ChangeKind.GENERATED_HEADER_CHANGED,
    ChangeKind.PUBLIC_TYPEDEF_TARGET_CHANGED,
    # L4 source-replay removals / constexpr body — tests/test_l3l4l5_new_kinds.py.
    ChangeKind.PUBLIC_MACRO_REMOVED,
    ChangeKind.PUBLIC_HEADER_ADDED,  # test_public_header_files.py
    ChangeKind.PUBLIC_HEADER_REMOVED,
    ChangeKind.PUBLIC_INCLUDE_REMOVED,
    ChangeKind.FOREIGN_INCLUDE_REMOVED,
    ChangeKind.PUBLIC_MACRO_ADDED,
    ChangeKind.PUBLIC_MACRO_EXPANSION_CHANGED,
    ChangeKind.PUBLIC_MACRO_VERSION_CHANGED,
    ChangeKind.INLINE_FUNCTION_REMOVED,
    ChangeKind.PUBLIC_TYPEDEF_REMOVED,
    # ADR-038 C.8 fact-set/coverage — tests/test_fact_set.py.
    ChangeKind.SOURCE_FACT_COVERAGE_INCOMPLETE,
    # G29 Phase 6 consumer-compiled dependency (header-graph tier) — tests/test_consumer_compiled_dependency_findings.py.
    ChangeKind.PUBLIC_CONSUMER_COMPILED_DEPENDENCY_CHANGED,
    # G29 Phase 6 virtual-dispatch set — tests/test_virtual_dispatch_set_findings.py.
    ChangeKind.PUBLIC_VIRTUAL_DISPATCH_SET_CHANGED,
    # Source graph (ADR-031 D6) — exercised in tests/test_source_graph.py.
    ChangeKind.PUBLIC_REACHABILITY_CHANGED,
    ChangeKind.SOURCE_TO_BINARY_MAPPING_CHANGED,
    ChangeKind.GENERATED_HEADER_REACHES_PUBLIC_API,
    ChangeKind.CALL_GRAPH_PUBLIC_ENTRY_REACHABILITY_CHANGED,
    ChangeKind.INCLUDE_GRAPH_PUBLIC_HEADER_DRIFT,
    ChangeKind.BUILD_OPTION_REACHES_PUBLIC_SYMBOL,
    # L5 version-over-version graph deltas — tests/test_l3l4l5_new_kinds.py.
    ChangeKind.PUBLIC_API_INTERNAL_DEPENDENCY_ADDED,
    ChangeKind.PUBLIC_DEPENDENCY_ROLE_CHANGED,
    ChangeKind.PUBLIC_DEPENDENCY_ROLE_UNKNOWN,
    ChangeKind.TARGET_DEPENDENCY_ADDED,
    ChangeKind.EXPORTED_SYMBOL_SOURCE_OWNER_CHANGED,
    # ELF loader-visible data storage groups — tests/test_elf_object_alias_storage.py.
    ChangeKind.EXPORTED_OBJECT_ALIAS_CHANGED,
    # G31 Phase B graph reconciliation (ADR-048) — tests/test_graph_reconcile.py.
    ChangeKind.DECLARATION_RENAMED,
    ChangeKind.DECLARATION_MOVED,
    ChangeKind.DECLARATION_IDENTITY_RECONCILED,
    ChangeKind.DECLARATION_COORDINATES_SHIFTED,
    ChangeKind.DECLARATION_IDENTITY_RECONCILED_UNRESOLVED,
    ChangeKind.DECLARATION_IDENTITY_UNCHANGED,
    # G31 Phase D public-dependency rename (ADR-048) — tests/test_graph_dependency_renames.py.
    ChangeKind.PUBLIC_API_INTERNAL_TYPE_RENAMED,
    # Intra-version cross-source validation (tests/test_cross_source_checks.py).
    ChangeKind.EXPORTED_NOT_PUBLIC,
    ChangeKind.PUBLIC_NOT_EXPORTED,
    ChangeKind.HEADER_BUILD_CONTEXT_MISMATCH,
    ChangeKind.PRIVATE_HEADER_LEAK,
    ChangeKind.ODR_TYPE_VARIANT,
    ChangeKind.PUBLIC_TO_INTERNAL_DEPENDENCY,
    ChangeKind.UNVERSIONED_EXPORTED_SYMBOL,
    ChangeKind.RTTI_FOR_INTERNAL_TYPE,
    ChangeKind.IDENTITY_COLLISION_DETECTED,
    # Evidence-coherence cross-checks (tests/test_cross_source_checks.py, AC-008/AC-009).
    ChangeKind.COMPILE_CONTEXT_CONFLICT,
    ChangeKind.SOURCE_SURFACE_DSO_MISMATCH,
    # P0 evidence-coherence audit follow-up — DWARF-vs-header-AST layout
    # backfill coherence (tests/test_diff_layout_coherence.py).
    ChangeKind.HEADER_BINARY_CONTEXT_MISMATCH,
    # Cross-implementation stdlib compatibility (tests/test_diff_stdlib_impl.py).
    ChangeKind.STDLIB_IMPLEMENTATION_CHANGED,
    ChangeKind.LIBCPP_ABI_VERSION_CHANGED,
    # Fine-grained class-layout descriptor (tests/test_diff_layout.py).
    ChangeKind.BASE_CLASS_OFFSET_CHANGED,
    ChangeKind.VPTR_INTRODUCED,
    ChangeKind.TRIVIALLY_COPYABLE_LOST,
    ChangeKind.STANDARD_LAYOUT_LOST,
    ChangeKind.TAIL_PADDING_REUSE_CHANGED,
    ChangeKind.LAYOUT_UNVERIFIABLE,
    ChangeKind.LAYOUT_BUILD_CONFIG_UNVERIFIED,
    ChangeKind.METHOD_ACCESS_CHANGED,
    ChangeKind.NEEDED_ADDED,
    ChangeKind.NEEDED_REMOVED,
    ChangeKind.PARAM_BECAME_VA_LIST,
    ChangeKind.PARAM_DEFAULT_VALUE_CHANGED,
    ChangeKind.PARAM_DEFAULT_VALUE_ADDED,
    ChangeKind.PARAM_DEFAULT_VALUE_REMOVED,
    ChangeKind.PARAM_LOST_VA_LIST,
    ChangeKind.PARAM_POINTER_LEVEL_CHANGED,
    ChangeKind.PARAM_RENAMED,
    ChangeKind.PARAM_RESTRICT_CHANGED,
    ChangeKind.PARAM_RESTRICT_ADDED,
    ChangeKind.PARAM_POINTEE_QUALIFIER_ADDED,
    ChangeKind.PARAM_POINTEE_QUALIFIER_CHANGED,
    ChangeKind.FUNC_RETURN_POINTEE_QUALIFIER_ADDED,
    ChangeKind.FUNC_RETURN_POINTEE_QUALIFIER_REMOVED,
    ChangeKind.FUNC_RETURN_POINTEE_QUALIFIER_CHANGED,
    ChangeKind.OVERLOAD_AMBIGUITY_INTRODUCED,
    ChangeKind.REMOVED_CONST_OVERLOAD,
    ChangeKind.RETURN_POINTER_LEVEL_CHANGED,
    ChangeKind.RPATH_CHANGED,
    ChangeKind.RUNPATH_CHANGED,
    ChangeKind.SONAME_CHANGED,
    ChangeKind.SONAME_MISSING,
    ChangeKind.COMPAT_VERSION_CHANGED,
    ChangeKind.MACHO_CPU_TYPE_CHANGED,
    ChangeKind.PE_FORWARDER_CHANGED,
    ChangeKind.PE_MACHINE_CHANGED,
    ChangeKind.VISIBILITY_LEAK,
    ChangeKind.SOURCE_LEVEL_KIND_CHANGED,
    ChangeKind.STRUCT_ALIGNMENT_CHANGED,
    ChangeKind.STRUCT_FIELD_OFFSET_CHANGED,
    ChangeKind.STRUCT_FIELD_REMOVED,
    ChangeKind.STRUCT_FIELD_TYPE_CHANGED,
    ChangeKind.STRUCT_PACKING_CHANGED,
    ChangeKind.STRUCT_SIZE_CHANGED,
    ChangeKind.SYMBOL_BINDING_CHANGED,
    ChangeKind.SYMBOL_BINDING_STRENGTHENED,
    ChangeKind.SYMBOL_SIZE_CHANGED,
    ChangeKind.SYMBOL_SIZE_CHANGED_CONST_OBJECT,
    ChangeKind.SYMBOL_SIZE_CHANGED_INTERNAL,
    ChangeKind.SYMBOL_TYPE_CHANGED,
    ChangeKind.SYMBOL_VERSION_DEFINED_REMOVED,
    ChangeKind.SYMBOL_VERSION_DEFINED_ADDED,
    ChangeKind.SYMBOL_VERSION_REQUIRED_ADDED,
    ChangeKind.SYMBOL_VERSION_REQUIRED_ADDED_COMPAT,
    ChangeKind.SYMBOL_VERSION_REQUIRED_REMOVED,
    ChangeKind.TOOLCHAIN_FLAG_DRIFT,
    ChangeKind.VECTOR_ABI_CHANGED,
    ChangeKind.TYPEDEF_BASE_CHANGED,
    ChangeKind.TYPEDEF_REMOVED,
    ChangeKind.TYPEDEF_ADDED,
    ChangeKind.TOOLCHAIN_VERSION_CHANGED,
    ChangeKind.TYPE_ADDED,
    ChangeKind.TYPE_ALIGNMENT_CHANGED,
    ChangeKind.TYPE_BASE_CHANGED,
    ChangeKind.TYPE_BECAME_OPAQUE,
    ChangeKind.TYPE_FIELD_ADDED,
    ChangeKind.TYPE_FIELD_ADDED_COMPATIBLE,
    ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
    ChangeKind.TYPE_FIELD_REMOVED,
    ChangeKind.TYPE_FIELD_TYPE_CHANGED,
    ChangeKind.TYPE_KIND_CHANGED,
    ChangeKind.TYPE_REMOVED,
    ChangeKind.TYPE_SIZE_CHANGED,
    ChangeKind.TYPE_VISIBILITY_CHANGED,
    ChangeKind.TYPE_VTABLE_CHANGED,
    ChangeKind.UNION_FIELD_ADDED,
    ChangeKind.UNION_FIELD_REMOVED,
    ChangeKind.UNION_FIELD_TYPE_CHANGED,
    ChangeKind.UNION_FIRST_MEMBER_CHANGED,  # test_union_alternatives.py
    ChangeKind.USED_RESERVED_FIELD,
    ChangeKind.VAR_ACCESS_CHANGED,
    ChangeKind.VAR_ACCESS_WIDENED,
    ChangeKind.VAR_ADDED,
    ChangeKind.VAR_ADDED_ELF_ONLY,
    # tests/test_surface_fact_split.py::
    # TestExportLossIsDetectedForEveryDeclarationKind asserts this kind's
    # finding, its surface_facts stamp, and that it is not reported as a
    # removal, for both declaration kinds.
    ChangeKind.VAR_VISIBILITY_CHANGED,
    # Same test class, data-symbol half.
    ChangeKind.VAR_EXPORT_ADDED,
    ChangeKind.VAR_BECAME_CONST,
    ChangeKind.VAR_LOST_CONST,
    ChangeKind.VAR_REMOVED,
    # tests/test_checker.py::TestElfOnlyRemovals::test_var_removed_elf_only
    # and tests/test_export_reconciliation_and_obligations.py assert this
    # kind's finding and its verdict (`by_symbol["_ZTV3Foo"].kind.value ==
    # "var_removed_elf_only"`); #1308 added the kind and those tests but
    # not this entry or the evidence-provenance bucket.
    ChangeKind.VAR_REMOVED_ELF_ONLY,
    ChangeKind.VAR_TYPE_CHANGED,
    ChangeKind.VAR_VALUE_CHANGED,
    ChangeKind.VALUE_ABI_TRAIT_CHANGED,
    # Inline attribute changes (ABICC issue #125)
    ChangeKind.FUNC_BECAME_INLINE,
    ChangeKind.FUNC_LOST_INLINE,
    # PR #89: ELF fallback for = delete and template inner-type analysis
    ChangeKind.FUNC_DELETED_ELF_FALLBACK,
    ChangeKind.TEMPLATE_PARAM_TYPE_CHANGED,
    ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED,
    # Symbol origin detection
    ChangeKind.SYMBOL_LEAKED_FROM_DEPENDENCY_CHANGED,
    # Version-stamped typedef sentinels (libpng-style compile-time version checks)
    ChangeKind.TYPEDEF_VERSION_SENTINEL,
    # case51: ELF visibility default↔protected
    ChangeKind.FUNC_VISIBILITY_PROTECTED_CHANGED,
    # WS-4a: ELF st_other visibility transitions (DEFAULT↔PROTECTED)
    ChangeKind.SYMBOL_ELF_VISIBILITY_CHANGED,
    # ELF visibility, executable stack, symbol rename batch
    ChangeKind.EXECUTABLE_STACK,
    ChangeKind.EXECUTABLE_STACK_REMOVED,
    # Security-hardening drift (G12) — see TestSecurityHardeningDrift in
    # tests/test_diff_platform_deep.py.
    ChangeKind.RELRO_WEAKENED,
    ChangeKind.PIE_DISABLED,
    ChangeKind.STACK_CANARY_REMOVED,
    ChangeKind.FORTIFY_SOURCE_WEAKENED,
    ChangeKind.WRITABLE_EXECUTABLE_SEGMENT,
    ChangeKind.SYMBOL_RENAMED_BATCH,
    ChangeKind.FUNC_LIKELY_RENAMED,
    # Gap analysis: new checks
    ChangeKind.FUNC_REF_QUAL_CHANGED,
    ChangeKind.FUNC_LANGUAGE_LINKAGE_CHANGED,
    ChangeKind.SYMBOL_VERSION_ALIAS_CHANGED,
    ChangeKind.TLS_VAR_SIZE_CHANGED,
    ChangeKind.PROTECTED_VISIBILITY_CHANGED,
    ChangeKind.GLIBCXX_DUAL_ABI_FLIP_DETECTED,
    ChangeKind.INLINE_NAMESPACE_MOVED,
    ChangeKind.VTABLE_SYMBOL_IDENTITY_CHANGED,
    ChangeKind.VTABLE_SLOT_COUNT_CHANGED,
    ChangeKind.RTTI_INHERITANCE_CHANGED,
    # CPython extension modules (abi3 / Py_LIMITED_API) — tests/test_python_ext.py
    ChangeKind.PYTHON_STABLE_ABI_VIOLATION,
    ChangeKind.PYTHON_ABI3_DROPPED,
    ChangeKind.PYTHON_GIL_ABI_CHANGED,
    ChangeKind.PYTHON_ABI3_FLOOR_RAISED,
    # Toolchain / runtime environment drift (tests/test_environment_drift.py)
    ChangeKind.RUNTIME_FLOOR_RAISED,
    ChangeKind.PLATFORM_BASELINE_FLOOR_RAISED,
    ChangeKind.DT_RELR_INTRODUCED,
    ChangeKind.DT_RELR_REMOVED,
    ChangeKind.RPATH_TYPE_CHANGED,
    ChangeKind.HASH_STYLE_REMOVED,
    ChangeKind.TIME64_ABI_CHANGED,
    # Composition compatibility, Wave A (tests/test_composition_compat.py)
    ChangeKind.RUNTIME_SYMBOL_PROVIDER_CHANGED,
    ChangeKind.RUNTIME_WEAK_RESOLUTION_CHANGED,
    ChangeKind.NEEDED_ORDER_CHANGED,
    ChangeKind.SYMBOLIC_BINDING_MODE_CHANGED,
    ChangeKind.TEXT_RELOCATION_INTRODUCED,
    ChangeKind.TEXT_RELOCATION_REMOVED,
    ChangeKind.PE_ORDINAL_RETARGETED,
    ChangeKind.PE_IMPORT_LOAD_MODE_CHANGED,
    ChangeKind.WCHAR_MODEL_CHANGED,
    # exercised by tests/test_appcompat.py (ADR-044 P2 item 1)
    ChangeKind.CONSUMER_REQUIRED_SYMBOL_REMOVED,
    # G23 Phase A — Linux ELF artifact facts (tests/test_g23_elf_facts.py)
    ChangeKind.STATIC_TLS_INTRODUCED,
    ChangeKind.STATIC_TLS_REMOVED,
    ChangeKind.CET_PROTECTION_WEAKENED,
    ChangeKind.BRANCH_PROTECTION_WEAKENED,
    ChangeKind.CET_PROTECTION_IMPROVED,
    ChangeKind.BRANCH_PROTECTION_IMPROVED,
    ChangeKind.ELF_MACHINE_CHANGED,
    ChangeKind.SYSV_RETURN_STATE_VIOLATED,
    ChangeKind.ELF_CLASS_CHANGED,
    ChangeKind.ELF_ABI_FLAGS_CHANGED,
    ChangeKind.ELF_OSABI_CHANGED,
    ChangeKind.SYMBOL_BINDING_BECAME_UNIQUE,
    ChangeKind.SYMBOL_BINDING_LOST_UNIQUE,
    # G23 Phase B1 — Itanium thunk/VTT machinery (tests/test_g23_vtable_b1.py)
    ChangeKind.SECONDARY_DESTRUCTOR_ENTRY_EFFECT_CHANGED,
    ChangeKind.VTABLE_THUNK_OFFSET_CHANGED,
    ChangeKind.VTABLE_THUNK_SET_CHANGED,
    ChangeKind.VTT_SLOT_COUNT_CHANGED,
    ChangeKind.VTT_ENTRY_TARGET_CHANGED,  # same-size VTT, retargeted entry (tests/test_vtt_entry_targets.py)
    # G23 Phase B2 — L1 DWARF vtable-group reconstruction (tests/test_g23_vtable_b2.py)
    ChangeKind.SECONDARY_VTABLE_GROUP_CHANGED,
    ChangeKind.VIRTUAL_BASE_OFFSET_CHANGED,
    # G23 Phase D — ecosystem detectors (tests/test_g23_phase_d.py)
    ChangeKind.UNNAMED_TYPE_IN_PUBLIC_ABI,
    ChangeKind.LONG_DOUBLE_ABI_CHANGED,
    ChangeKind.KABI_SYMBOL_REMOVED,
    ChangeKind.KABI_SYMBOL_ADDED,
    ChangeKind.KABI_CRC_CHANGED,
    ChangeKind.KABI_EXPORT_TYPE_CHANGED,
    ChangeKind.KABI_SYMBOL_NAMESPACE_CHANGED,
    # Python-level API of an extension module (G23) — tests/test_python_api.py
    ChangeKind.PYTHON_API_FUNCTION_REMOVED,
    ChangeKind.PYTHON_API_FUNCTION_ADDED,
    ChangeKind.PYTHON_API_CLASS_REMOVED,
    ChangeKind.PYTHON_API_CLASS_ADDED,
    ChangeKind.PYTHON_API_METHOD_REMOVED,
    ChangeKind.PYTHON_API_METHOD_ADDED,
    ChangeKind.PYTHON_API_PARAMETER_REMOVED,
    ChangeKind.PYTHON_API_PARAMETER_ADDED,
    ChangeKind.PYTHON_API_PARAMETER_RENAMED,
    ChangeKind.PYTHON_API_DEFAULT_REMOVED,
    ChangeKind.PYTHON_API_PARAMETER_TYPE_CHANGED,
    ChangeKind.PYTHON_API_RETURN_TYPE_CHANGED,
    ChangeKind.PYTHON_API_PARAMETER_KIND_CHANGED,
    ChangeKind.PYTHON_API_CALLABLE_KIND_CHANGED,
    ChangeKind.PYTHON_API_OVERLOAD_REMOVED,
    ChangeKind.PYTHON_API_STUB_INVALID,
    ChangeKind.ABI_SURFACE_EXPLOSION,
    # SYCL Plugin Interface (ADR-020b)
    ChangeKind.SYCL_IMPLEMENTATION_CHANGED,
    ChangeKind.SYCL_PI_VERSION_CHANGED,
    ChangeKind.SYCL_PI_ENTRYPOINT_REMOVED,
    ChangeKind.SYCL_PI_ENTRYPOINT_ADDED,
    ChangeKind.SYCL_IMAGE_PACKAGING_CHANGED,
    ChangeKind.SYCL_IMAGE_TARGET_REMOVED,
    ChangeKind.SYCL_IMAGE_COVERAGE_UNKNOWN,
    ChangeKind.SYCL_KERNEL_ASPECT_REQUIRED,
    ChangeKind.SYCL_KERNEL_DEVICE_RESOURCES_INCREASED,
    ChangeKind.SYCL_KERNEL_LAUNCH_SIZE_REQUIRED,
    ChangeKind.SYCL_KERNEL_ARGUMENT_ABI_CHANGED,
    ChangeKind.SYCL_KERNEL_REMOVED,
    ChangeKind.SYCL_DEVICE_GLOBAL_SIZE_CHANGED,
    ChangeKind.SYCL_SPEC_CONSTANT_SIZE_CHANGED,
    ChangeKind.SYCL_SPEC_CONSTANT_REMOVED,
    ChangeKind.SYCL_SPEC_CONSTANT_DEFAULT_CHANGED,
    ChangeKind.SYCL_DEVICE_EXPORT_REMOVED,
    ChangeKind.SYCL_DEVICE_FUNCTION_ABI_CHANGED,
    # tests/test_sycl_spirv_builtin_storage.py
    ChangeKind.SYCL_SPIRV_BUILTIN_STORAGE_CLASS_CHANGED,
    ChangeKind.SYCL_SPIRV_BUILTIN_STORAGE_CLASS_UNVERIFIED,
    ChangeKind.SYCL_PLUGIN_REMOVED,
    ChangeKind.SYCL_PLUGIN_ADDED,
    ChangeKind.SYCL_PLUGIN_SEARCH_PATH_CHANGED,
    ChangeKind.SYCL_RUNTIME_VERSION_CHANGED,
    ChangeKind.SYCL_BACKEND_DRIVER_REQ_CHANGED,
    # ELF symbol-version policy checks
    ChangeKind.SYMBOL_VERSION_NODE_REMOVED,
    ChangeKind.SYMBOL_MOVED_VERSION_NODE,
    ChangeKind.SONAME_BUMP_RECOMMENDED,
    ChangeKind.SONAME_BUMP_UNNECESSARY,
    ChangeKind.VERSION_SCRIPT_MISSING,
    # Flexible array member detection (libabigail parity)
    ChangeKind.FLEXIBLE_ARRAY_MEMBER_CHANGED,
    # DWARF-based = delete detection (P3 gap)
    ChangeKind.FUNC_DELETED_DWARF,
    # Internal-namespace leak via public API (detail:: leak pattern)
    # Exercised in tests/test_internal_leak.py.
    ChangeKind.INTERNAL_TYPE_LEAKS_VIA_PUBLIC_API,
    # library-family pattern detectors (case77–case89) — exercised in tests/test_cpp_pattern_detectors.py
    ChangeKind.INSTANTIATION_MISSING_FROM_BINARY,
    ChangeKind.SERIALIZATION_TAG_CHANGED,
    ChangeKind.SYCL_OVERLOAD_SET_REMOVED,
    ChangeKind.CPU_DISPATCH_ISA_DROPPED,
    ChangeKind.BUNDLE_SONAME_SKEW,
    ChangeKind.TAG_TYPE_RENAMED,
    ChangeKind.DEFAULT_TEMPLATE_ARG_CHANGED,
    ChangeKind.TEMPLATE_PARAM_DEFAULT_CHANGED,
    ChangeKind.INLINE_BODY_REFERENCES_RENAMED_MEMBER,
    # Bundle / multi-library findings (ADR-023).
    # Exercised in tests/test_bundle.py.
    ChangeKind.BUNDLE_INTRA_DEP_REMOVED,
    ChangeKind.BUNDLE_INTRA_DEP_SIGNATURE_CHANGED,
    ChangeKind.BUNDLE_INTRA_TYPE_CHANGED,
    ChangeKind.BUNDLE_PROVIDER_CHANGED,
    ChangeKind.BUNDLE_MANIFEST_INSTANTIATION_REMOVED,
    ChangeKind.BUNDLE_MANIFEST_INSTANTIATION_ADDED,
    ChangeKind.BUNDLE_LIBRARY_REMOVED,
    ChangeKind.BUNDLE_LIBRARY_ADDED,
    # ADR-065 S3 -- tests/test_package_component_inventory.py (the policy's
    # own derivation, over the whole policy x acquisition-state domain) and
    # tests/test_release_package_inventory_cli.py (through the real `compare`
    # CLI on a package-archive pair, which is the only operand shape that can
    # produce them).
    ChangeKind.SUPPORT_PROMISE_COMPONENT_RETIRED,
    ChangeKind.SUPPORT_PROMISE_COMPONENT_INTRODUCED,
    ChangeKind.BUNDLE_INTRA_DEP_VERSION_DRIFT,
    # ADR-056 audit-mode bundle finding (scan --artifact-set, no old side).
    # Exercised in tests/test_bundle.py.
    ChangeKind.BUNDLE_UNRESOLVED_INTRA_DEPENDENCY,
    # G38 Phase 4 C-boundary signature-evidence gate.
    # Exercised in tests/test_bundle_signature_evidence.py.
    ChangeKind.BUNDLE_INTRA_DEP_SIGNATURE_UNVERIFIED,
    # What the libraries of one release show together. Exercised in
    # tests/test_bundle_between_libraries.py.
    ChangeKind.BUNDLE_DUPLICATE_PROVIDER,
    ChangeKind.BUNDLE_MANIFEST_ENTRY_UNSATISFIED,
    # Explicit specifier transitions — exercised in tests/test_explicit_ctor.py
    ChangeKind.CTOR_EXPLICIT_ADDED,
    ChangeKind.CTOR_EXPLICIT_REMOVED,
    # Constructor-overload-ambiguity risk heuristic — exercised in
    # tests/test_explicit_ctor.py::TestCtorOverloadAmbiguityRisk
    ChangeKind.CTOR_OVERLOAD_AMBIGUITY_RISK,
    # Class `final`-specifier transitions — exercised in
    # tests/test_new_detectors.py::TestTypeFinalityChanged
    ChangeKind.TYPE_BECAME_FINAL,
    ChangeKind.TYPE_LOST_FINAL,
    # CastXML schema-completeness kinds — exercised in
    # tests/test_castxml_schema_completeness.py
    ChangeKind.TYPE_BECAME_ABSTRACT,
    ChangeKind.TYPE_LOST_ABSTRACT,
    ChangeKind.ENUM_BECAME_SCOPED,
    ChangeKind.ENUM_LOST_SCOPED,
    ChangeKind.FUNC_OVERRIDE_SPECIFIER_ADDED,
    # tests/test_function_final_specifier.py
    ChangeKind.FUNC_BECAME_FINAL,
    ChangeKind.FUNC_LOST_FINAL,
    ChangeKind.FUNC_OVERRIDE_SPECIFIER_REMOVED,
    ChangeKind.FIELD_DEFAULT_INITIALIZER_REMOVED,
    ChangeKind.FIELD_DEFAULT_INITIALIZER_CHANGED,
    ChangeKind.FUNC_DEPRECATED_ADDED,
    ChangeKind.FUNC_DEPRECATED_REMOVED,
    ChangeKind.VAR_DEPRECATED_ADDED,
    ChangeKind.VAR_DEPRECATED_REMOVED,
    ChangeKind.TYPE_DEPRECATED_ADDED,
    ChangeKind.TYPE_DEPRECATED_REMOVED,
    ChangeKind.ENUM_DEPRECATED_ADDED,
    ChangeKind.ENUM_DEPRECATED_REMOVED,
    ChangeKind.FIELD_DEPRECATED_ADDED,
    ChangeKind.FIELD_DEPRECATED_REMOVED,
    # Namespace-shape patterns — exercised in tests/test_diff_namespaces.py
    ChangeKind.EXPERIMENTAL_GRADUATED,
    ChangeKind.EXPERIMENTAL_REMOVED_WITHOUT_REPLACEMENT,
    ChangeKind.STD_REEXPORT_REMOVED,
    ChangeKind.INLINE_NAMESPACE_VERSION_BUMPED,
    # Template / overload-set patterns — exercised in tests/test_diff_templates.py
    ChangeKind.INTERNAL_TEMPLATE_LEAKS_VIA_PUBLIC_API,
    ChangeKind.CPO_KIND_CHANGED,
    ChangeKind.OVERLOAD_SET_REROUTED,
    # KDE C++ binary-compatibility gaps — exercised in tests/test_kde_compat_detectors.py
    ChangeKind.OVERLOAD_ADDED,
    ChangeKind.VIRTUAL_METHOD_ADDED,
    ChangeKind.MANDATORY_TEMPLATE_PARAM_ADDED,
    # Template heads and lost aggregates: tests/test_template_contract_integration.py
    ChangeKind.AGGREGATE_INITIALIZATION_LOST,
    ChangeKind.UNSPECIFIED_RETURN_NOW_NAMED,
    # Build-config / probe-harness patterns — exercised in tests/test_diff_build_config.py
    ChangeKind.API_DEPENDS_ON_CONSUMER_ENV,
    # Paired compiler evidence in tests/test_consumer_probe_rejected.py.
    ChangeKind.CONSUMER_PROBE_REJECTED,
    ChangeKind.CONCEPT_TIGHTENED,
    ChangeKind.CXX_STANDARD_FLOOR_RAISED,
    ChangeKind.BEHAVIOURAL_DEFAULT_CHANGED,
    # Hidden friend transitions — exercised in tests/test_hidden_friends.py
    ChangeKind.HIDDEN_FRIEND_ADDED,
    ChangeKind.HIDDEN_FRIEND_REMOVED,
    # Modern-C++/oneAPI ABI hazards — exercised in tests/test_new_detectors.py
    ChangeKind.INTEGER_MODEL_CHANGED,
    ChangeKind.ABI_TAG_CHANGED,
    ChangeKind.CHAR8T_MIGRATION,
    ChangeKind.BIT_INT_WIDTH_CHANGED,
    ChangeKind.ATOMIC_QUALIFIER_CHANGED,
    # API-surface intelligence anti-patterns (ADR-027) — exercised in
    # tests/test_idioms.py (detection) and tests/test_pattern_verdicts.py
    # (diff-time transitions and modulation).
    ChangeKind.PUBLIC_API_EXPOSES_STL_BY_VALUE,
    ChangeKind.POLYMORPHIC_TYPE_NON_VIRTUAL_DTOR,
    ChangeKind.OPAQUE_INVARIANT_BROKEN,
    ChangeKind.HANDLE_TYPE_CHANGED,
    # API-surface metric drift (ADR-027 D1.2) — exercised in
    # tests/test_surface_metrics_drift.py.
    ChangeKind.PUBLIC_SURFACE_GREW,
    ChangeKind.PUBLIC_SURFACE_SHRANK,
    ChangeKind.UNDOCUMENTED_EXPORT_RATIO_INCREASED,
    # tests/test_export_resolution.py
    ChangeKind.UNRESOLVED_EXPORT_RATIO_INCREASED,
    # Coverage extension (loader/PE/Mach-O/language) — exercised in
    # tests/test_coverage_extension_{elf,pe,macho,lang}.py.
    ChangeKind.IMPORTED_SYMBOL_ADDED,
    ChangeKind.IMPORTED_SYMBOL_REMOVED,
    ChangeKind.INTERPRETER_CHANGED,
    ChangeKind.BIND_NOW_DISABLED,
    ChangeKind.ELF_ENDIANNESS_CHANGED,
    ChangeKind.X86_ISA_BASELINE_RAISED,
    # Producer-side root of the same ISA requirement; tests/unit/compare/test_target_isa_detector.py.
    ChangeKind.TARGET_ISA_CHANGED,
    # libstdc++ dual-ABI flip root cause; tests/unit/compare/test_glibcxx_dual_abi_detector.py.
    ChangeKind.GLIBCXX_DUAL_ABI_CHANGED,
    ChangeKind.OS_DEPLOYMENT_FLOOR_RAISED,
    ChangeKind.DYNAMIC_LOADING_FLAGS_CHANGED,
    ChangeKind.EXPORTED_OBJECT_ALIGNMENT_REDUCED,
    ChangeKind.ELF_INIT_FINI_CHANGED,
    ChangeKind.ALLOCATOR_REPLACEMENT_ADDED,
    ChangeKind.ALLOCATOR_REPLACEMENT_REMOVED,
    ChangeKind.PE_HARDENING_WEAKENED,
    ChangeKind.PE_HARDENING_IMPROVED,
    ChangeKind.LIBRARY_VERSION_DOWNGRADED,
    ChangeKind.MACHO_FILETYPE_CHANGED,
    ChangeKind.MACHO_LINKAGE_FLAGS_CHANGED,
    ChangeKind.MACHO_REEXPORT_CHANGED,
    ChangeKind.FUNC_VARIADIC_ADDED,
    ChangeKind.FUNC_VARIADIC_REMOVED,
    ChangeKind.FUNC_CONTRACT_ATTRIBUTE_ADDED,
    ChangeKind.FUNC_CONTRACT_ATTRIBUTE_REMOVED,
    ChangeKind.VAR_ALIGNMENT_CHANGED,
    ChangeKind.FUNC_EXCEPTION_SPEC_CHANGED,
    # exercised by tests/test_diff_numpy_capi.py (G26)
    ChangeKind.NUMPY_CAPI_CONSUMPTION_ADDED,
    ChangeKind.NUMPY_CAPI_CONSUMPTION_REMOVED,
    ChangeKind.NUMPY_TARGET_FLOOR_RAISED,
    ChangeKind.NUMPY_METADATA_UNDERSTATES_REQUIRED_VERSION,
    ChangeKind.NUMPY_ABI_MAJOR_INCOMPATIBLE,
    # exercised by tests/test_environment_drift.py::TestMusllinuxGlibcDependency
    # and tests/test_diff_wheel_deployment.py (G27)
    ChangeKind.MUSLLINUX_GLIBC_DEPENDENCY_DETECTED,
    ChangeKind.MACOS_DEPLOYMENT_TARGET_RAISED,
    ChangeKind.WHEEL_TAG_ARCHITECTURE_MISMATCH,
    ChangeKind.WHEEL_RPATH_NOT_PORTABLE,
    ChangeKind.WHEEL_CLOSURE_DEPENDENCY_VIOLATION,
}


def test_all_change_kinds_covered() -> None:
    """Every ChangeKind enum member must appear in ASSERTED_CHANGE_KINDS.

    If this test fails, a new ChangeKind was added without a corresponding
    test scenario.  Add the member to ASSERTED_CHANGE_KINDS *and* write a
    test that exercises it.
    """
    all_kinds = set(ChangeKind)
    missing = all_kinds - ASSERTED_CHANGE_KINDS
    assert not missing, (
        f"ChangeKind members lack test coverage — add tests and update "
        f"ASSERTED_CHANGE_KINDS: {sorted(m.name for m in missing)}"
    )


# ── Helpers ──────────────────────────────────────────────────────────────────


def _snap(**kwargs: object) -> AbiSnapshot:
    defaults: dict[str, object] = dict(library="lib.so", version="1.0")
    defaults.update(kwargs)
    return AbiSnapshot(**defaults)  # type: ignore[arg-type]


def _func(name: str, mangled: str, **kwargs: object) -> Function:
    defaults: dict[str, object] = dict(return_type="void", visibility=Visibility.PUBLIC)
    defaults.update(kwargs)
    return Function(name=name, mangled=mangled, **defaults)  # type: ignore[arg-type]


def _var(name: str, mangled: str, type_: str, **kwargs: object) -> Variable:
    defaults: dict[str, object] = dict(visibility=Visibility.PUBLIC)
    defaults.update(kwargs)
    return Variable(name=name, mangled=mangled, type=type_, **defaults)  # type: ignore[arg-type]


def _elf(**kwargs: object) -> ElfMetadata:
    defaults: dict[str, object] = dict(soname="libfoo.so.1")
    defaults.update(kwargs)
    return ElfMetadata(**defaults)  # type: ignore[arg-type]


def _elf_snap(elf: ElfMetadata, **kwargs: object) -> AbiSnapshot:
    s = _snap(**kwargs)
    s.elf = elf
    return s


def _kinds(result: DiffResult) -> set[ChangeKind]:
    return {c.kind for c in result.changes}


# ===========================================================================
# 1. SYMBOL_BINDING_STRENGTHENED — WEAK→GLOBAL transition (compatible)
#
# ABICC does not have this detector. This is abicheck-only.
# WEAK→GLOBAL means the symbol is more strongly bound; existing consumers
# that linked against the WEAK version will still resolve fine.
# ===========================================================================


class TestSymbolBindingStrengthened:
    def test_weak_to_global_detected(self) -> None:
        """WEAK→GLOBAL binding change should emit SYMBOL_BINDING_STRENGTHENED."""
        old_elf = _elf(
            symbols=[
                ElfSymbol(
                    name="foo", binding=SymbolBinding.WEAK, sym_type=SymbolType.FUNC
                ),
            ]
        )
        new_elf = _elf(
            symbols=[
                ElfSymbol(
                    name="foo", binding=SymbolBinding.GLOBAL, sym_type=SymbolType.FUNC
                ),
            ]
        )
        result = compare(_elf_snap(old_elf), _elf_snap(new_elf))
        assert ChangeKind.SYMBOL_BINDING_STRENGTHENED in _kinds(result)

    def test_weak_to_global_is_compatible(self) -> None:
        """Strengthening should NOT be BREAKING — it's compatible."""
        old_elf = _elf(
            symbols=[
                ElfSymbol(
                    name="bar", binding=SymbolBinding.WEAK, sym_type=SymbolType.FUNC
                ),
            ]
        )
        new_elf = _elf(
            symbols=[
                ElfSymbol(
                    name="bar", binding=SymbolBinding.GLOBAL, sym_type=SymbolType.FUNC
                ),
            ]
        )
        result = compare(_elf_snap(old_elf), _elf_snap(new_elf))
        assert ChangeKind.SYMBOL_BINDING_STRENGTHENED in _kinds(result)
        assert result.verdict == Verdict.COMPATIBLE

    def test_global_to_weak_is_not_strengthened(self) -> None:
        """GLOBAL→WEAK should emit SYMBOL_BINDING_CHANGED, not STRENGTHENED."""
        old_elf = _elf(
            symbols=[
                ElfSymbol(
                    name="baz", binding=SymbolBinding.GLOBAL, sym_type=SymbolType.FUNC
                ),
            ]
        )
        new_elf = _elf(
            symbols=[
                ElfSymbol(
                    name="baz", binding=SymbolBinding.WEAK, sym_type=SymbolType.FUNC
                ),
            ]
        )
        result = compare(_elf_snap(old_elf), _elf_snap(new_elf))
        assert ChangeKind.SYMBOL_BINDING_STRENGTHENED not in _kinds(result)
        assert ChangeKind.SYMBOL_BINDING_CHANGED in _kinds(result)


# ===========================================================================
# 2. VAR_ACCESS_WIDENED — private/protected→public (compatible)
#
# ABICC rule: Global_Data_Became_Public (Method_Became_Public analog)
# Widening access is always compatible — more code can use it.
# ===========================================================================


class TestVarAccessWidened:
    """``Variable.access`` is populated only by the castxml header-AST
    backend (G31 Phase C continued, schema v24) — see
    ``diff_symbols._diff_var_access``'s own docstring — so both sides here
    need ``ast_producer="castxml"``, unlike this module's other ``_snap()``
    calls.
    """

    def test_private_to_public_detected(self) -> None:
        """private→public variable access change should emit VAR_ACCESS_WIDENED."""
        old = _snap(
            ast_producer="castxml",
            from_headers=True,
            variables=[_var("g_val", "_g_val", "int", access=AccessLevel.PRIVATE)],
        )
        new = _snap(
            ast_producer="castxml",
            from_headers=True,
            variables=[_var("g_val", "_g_val", "int", access=AccessLevel.PUBLIC)],
        )
        result = compare(old, new)
        assert ChangeKind.VAR_ACCESS_WIDENED in _kinds(result)

    def test_protected_to_public_detected(self) -> None:
        """protected→public should also emit VAR_ACCESS_WIDENED."""
        old = _snap(
            ast_producer="castxml",
            from_headers=True,
            variables=[_var("g_val", "_g_val", "int", access=AccessLevel.PROTECTED)],
        )
        new = _snap(
            ast_producer="castxml",
            from_headers=True,
            variables=[_var("g_val", "_g_val", "int", access=AccessLevel.PUBLIC)],
        )
        result = compare(old, new)
        assert ChangeKind.VAR_ACCESS_WIDENED in _kinds(result)

    def test_widened_is_compatible(self) -> None:
        """Widening access should be COMPATIBLE, not BREAKING."""
        old = _snap(
            ast_producer="castxml",
            from_headers=True,
            variables=[_var("g_val", "_g_val", "int", access=AccessLevel.PRIVATE)],
        )
        new = _snap(
            ast_producer="castxml",
            from_headers=True,
            variables=[_var("g_val", "_g_val", "int", access=AccessLevel.PUBLIC)],
        )
        result = compare(old, new)
        assert ChangeKind.VAR_ACCESS_WIDENED in _kinds(result)
        assert result.verdict == Verdict.COMPATIBLE

    def test_narrowing_is_not_widened(self) -> None:
        """public→private should emit VAR_ACCESS_CHANGED, not VAR_ACCESS_WIDENED."""
        old = _snap(
            ast_producer="castxml",
            from_headers=True,
            variables=[_var("g_val", "_g_val", "int", access=AccessLevel.PUBLIC)],
        )
        new = _snap(
            ast_producer="castxml",
            from_headers=True,
            variables=[_var("g_val", "_g_val", "int", access=AccessLevel.PRIVATE)],
        )
        result = compare(old, new)
        assert ChangeKind.VAR_ACCESS_WIDENED not in _kinds(result)
        assert ChangeKind.VAR_ACCESS_CHANGED in _kinds(result)


# ===========================================================================
# 3. TYPE_VTABLE_CHANGED — vtable layout change (breaking)
#
# ABICC rules: Virtual_Table_Changed_Unknown, Virtual_Method_Position,
#              Overridden_Virtual_Method, etc.
# Any change to vtable entry order/contents breaks existing compiled code.
# ===========================================================================


class TestTypeVtableChanged:
    def test_vtable_reorder_detected(self) -> None:
        """Reordering vtable entries should emit TYPE_VTABLE_CHANGED."""
        old = _snap(
            types=[
                RecordType(
                    name="Base",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN4Base3fooEv", "_ZN4Base3barEv"],
                )
            ]
        )
        new = _snap(
            types=[
                RecordType(
                    name="Base",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN4Base3barEv", "_ZN4Base3fooEv"],
                )
            ]
        )
        result = compare(old, new)
        assert ChangeKind.TYPE_VTABLE_CHANGED in _kinds(result)

    def test_vtable_entry_added(self) -> None:
        """Adding a vtable entry should emit TYPE_VTABLE_CHANGED."""
        old = _snap(
            types=[
                RecordType(
                    name="Base",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN4Base3fooEv"],
                )
            ]
        )
        new = _snap(
            types=[
                RecordType(
                    name="Base",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN4Base3fooEv", "_ZN4Base3barEv"],
                )
            ]
        )
        result = compare(old, new)
        assert ChangeKind.TYPE_VTABLE_CHANGED in _kinds(result)

    def test_vtable_entry_removed(self) -> None:
        """Removing a vtable entry should emit TYPE_VTABLE_CHANGED."""
        old = _snap(
            types=[
                RecordType(
                    name="Base",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN4Base3fooEv", "_ZN4Base3barEv"],
                )
            ]
        )
        new = _snap(
            types=[
                RecordType(
                    name="Base",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN4Base3fooEv"],
                )
            ]
        )
        result = compare(old, new)
        assert ChangeKind.TYPE_VTABLE_CHANGED in _kinds(result)

    def test_vtable_change_is_breaking(self) -> None:
        """Vtable layout changes should be BREAKING."""
        old = _snap(
            types=[
                RecordType(
                    name="Widget",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN6Widget4drawEv", "_ZN6Widget6resizeEv"],
                )
            ]
        )
        new = _snap(
            types=[
                RecordType(
                    name="Widget",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN6Widget6resizeEv", "_ZN6Widget4drawEv"],
                )
            ]
        )
        result = compare(old, new)
        assert ChangeKind.TYPE_VTABLE_CHANGED in _kinds(result)
        assert result.verdict == Verdict.BREAKING

    def test_no_vtable_change_when_identical(self) -> None:
        """Identical vtable should NOT emit TYPE_VTABLE_CHANGED."""
        old = _snap(
            types=[
                RecordType(
                    name="Base",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN4Base3fooEv"],
                )
            ]
        )
        new = _snap(
            types=[
                RecordType(
                    name="Base",
                    kind="class",
                    size_bits=64,
                    vtable=["_ZN4Base3fooEv"],
                )
            ]
        )
        result = compare(old, new)
        assert ChangeKind.TYPE_VTABLE_CHANGED not in _kinds(result)


# ===========================================================================
# 4. TypedefToFunction — function-pointer typedef signature change
#
# ABICC RegTest: TypedefToFunction (C test)
# A typedef to a function pointer changes its parameter list.
# e.g., typedef int(*handler_t)(int) → typedef int(*handler_t)(int, int)
# The TYPEDEF_BASE_CHANGED detector should catch this.
# ===========================================================================


class TestTypedefToFunction:
    """Cover the last remaining ABICC RegTest gap: TypedefToFunction."""

    def test_funcptr_typedef_param_added(self) -> None:
        """Function-pointer typedef gains a parameter → TYPEDEF_BASE_CHANGED."""
        old = _snap(typedefs={"handler_t": "int(*)(int)"})
        new = _snap(typedefs={"handler_t": "int(*)(int, int)"})
        result = compare(old, new)
        assert ChangeKind.TYPEDEF_BASE_CHANGED in _kinds(result)
        change = next(
            c for c in result.changes if c.kind == ChangeKind.TYPEDEF_BASE_CHANGED
        )
        assert change.old_value == "int(*)(int)"
        assert change.new_value == "int(*)(int, int)"

    def test_funcptr_typedef_return_changed(self) -> None:
        """Function-pointer typedef return type changes → TYPEDEF_BASE_CHANGED."""
        old = _snap(typedefs={"callback_t": "int(*)(void)"})
        new = _snap(typedefs={"callback_t": "void(*)(void)"})
        result = compare(old, new)
        assert ChangeKind.TYPEDEF_BASE_CHANGED in _kinds(result)

    def test_funcptr_typedef_unchanged(self) -> None:
        """Identical function-pointer typedef → no change."""
        old = _snap(typedefs={"handler_t": "int(*)(int)"})
        new = _snap(typedefs={"handler_t": "int(*)(int)"})
        result = compare(old, new)
        assert ChangeKind.TYPEDEF_BASE_CHANGED not in _kinds(result)

    def test_funcptr_typedef_removed(self) -> None:
        """Function-pointer typedef removed → TYPEDEF_REMOVED."""
        old = _snap(typedefs={"handler_t": "int(*)(int)"})
        new = _snap(typedefs={})
        result = compare(old, new)
        assert ChangeKind.TYPEDEF_REMOVED in _kinds(result)

    def test_funcptr_typedef_is_breaking(self) -> None:
        """Changing a function-pointer typedef signature should be BREAKING."""
        old = _snap(typedefs={"fn_t": "void(*)(int)"})
        new = _snap(typedefs={"fn_t": "void(*)(int, float)"})
        result = compare(old, new)
        assert ChangeKind.TYPEDEF_BASE_CHANGED in _kinds(result)
        assert result.verdict == Verdict.BREAKING


# ===========================================================================
# FUNC_BECAME_INLINE / FUNC_LOST_INLINE (ABICC issue #125)
# ===========================================================================


class TestInlineTransitions:
    def test_func_became_inline_detected(self) -> None:
        """non-inline → inline transition should emit FUNC_BECAME_INLINE."""
        old = _snap(functions=[_func("compute", "_Z7computei", is_inline=False)])
        new = _snap(functions=[_func("compute", "_Z7computei", is_inline=True)])
        result = compare(old, new)
        assert ChangeKind.FUNC_BECAME_INLINE in _kinds(result)

    def test_func_became_inline_is_a_risk(self) -> None:
        """FUNC_BECAME_INLINE is a risk (ADR-081 2026-11 amendment): the break,
        when there is one, is the export vanishing, a finding of its own."""
        old = _snap(functions=[_func("foo", "_Z3foov", is_inline=False)])
        new = _snap(functions=[_func("foo", "_Z3foov", is_inline=True)])
        result = compare(old, new)
        assert ChangeKind.FUNC_BECAME_INLINE in _kinds(result)
        assert result.verdict == Verdict.COMPATIBLE_WITH_RISK

    def test_func_lost_inline_detected(self) -> None:
        """inline → non-inline transition should emit FUNC_LOST_INLINE."""
        old = _snap(functions=[_func("fast", "_Z4fasti", is_inline=True)])
        new = _snap(functions=[_func("fast", "_Z4fasti", is_inline=False)])
        result = compare(old, new)
        assert ChangeKind.FUNC_LOST_INLINE in _kinds(result)

    def test_func_lost_inline_is_compatible(self) -> None:
        """FUNC_LOST_INLINE must be classified as COMPATIBLE."""
        old = _snap(functions=[_func("bar", "_Z3barv", is_inline=True)])
        new = _snap(functions=[_func("bar", "_Z3barv", is_inline=False)])
        result = compare(old, new)
        assert ChangeKind.FUNC_LOST_INLINE in _kinds(result)
        assert result.verdict == Verdict.COMPATIBLE

    def test_inline_unchanged_no_report(self) -> None:
        """No change in inline attribute → no inline-transition event."""
        old = _snap(functions=[_func("baz", "_Z3bazv", is_inline=True)])
        new = _snap(functions=[_func("baz", "_Z3bazv", is_inline=True)])
        result = compare(old, new)
        assert ChangeKind.FUNC_BECAME_INLINE not in _kinds(result)
        assert ChangeKind.FUNC_LOST_INLINE not in _kinds(result)

    def test_func_became_inline_only_change(self) -> None:
        """FUNC_BECAME_INLINE transition must be the ONLY change emitted (isolation)."""
        old = _snap(functions=[_func("compute", "_Z7computei", is_inline=False)])
        new = _snap(functions=[_func("compute", "_Z7computei", is_inline=True)])
        result = compare(old, new)
        kinds = _kinds(result)
        assert ChangeKind.FUNC_BECAME_INLINE in kinds
        # No other unexpected changes — only FUNC_BECAME_INLINE
        unexpected = kinds - {ChangeKind.FUNC_BECAME_INLINE}
        assert not unexpected, f"Unexpected extra changes: {unexpected}"

    def test_func_lost_inline_only_change(self) -> None:
        """FUNC_LOST_INLINE transition must be the ONLY change emitted (isolation)."""
        old = _snap(functions=[_func("fast_path", "_Z9fast_pathv", is_inline=True)])
        new = _snap(functions=[_func("fast_path", "_Z9fast_pathv", is_inline=False)])
        result = compare(old, new)
        kinds = _kinds(result)
        assert ChangeKind.FUNC_LOST_INLINE in kinds
        # No other unexpected changes — only FUNC_LOST_INLINE
        unexpected = kinds - {ChangeKind.FUNC_LOST_INLINE}
        assert not unexpected, f"Unexpected extra changes: {unexpected}"


# ===========================================================================
# COMPAT_VERSION_CHANGED — Mach-O LC_ID_DYLIB compatibility version change
# ===========================================================================


class TestCompatVersionChanged:
    def test_compat_version_changed_detected(self) -> None:
        """compat_version change in Mach-O metadata emits COMPAT_VERSION_CHANGED."""
        old = _snap()
        old.macho = MachoMetadata(compat_version="1.0.0")
        new = _snap()
        new.macho = MachoMetadata(compat_version="2.0.0")
        result = compare(old, new)
        assert ChangeKind.COMPAT_VERSION_CHANGED in _kinds(result)

    def test_compat_version_unchanged_no_report(self) -> None:
        """Identical compat_version → no COMPAT_VERSION_CHANGED."""
        old = _snap()
        old.macho = MachoMetadata(compat_version="1.0.0")
        new = _snap()
        new.macho = MachoMetadata(compat_version="1.0.0")
        result = compare(old, new)
        assert ChangeKind.COMPAT_VERSION_CHANGED not in _kinds(result)

    def test_compat_version_gained_reported(self) -> None:
        """old=None, new=set → reported (library gains a compat contract)."""
        old = _snap()
        old.macho = MachoMetadata(compat_version="")
        new = _snap()
        new.macho = MachoMetadata(compat_version="1.0.0")
        result = compare(old, new)
        assert ChangeKind.COMPAT_VERSION_CHANGED in _kinds(result)
