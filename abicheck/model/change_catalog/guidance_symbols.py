# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Guidance rows for function, variable, parameter and Python-API kinds (see ``guidance.py``)."""

from __future__ import annotations

from .guidance_row import ConsumerAction as Do, GuidanceRow

ROWS: tuple[GuidanceRow, ...] = (
    (
        Do.CHANGE_SOURCE,
        "Restore the export, for example as a deprecated wrapper or alias, or ship the removal under a new major version and SONAME.",
        (
            "func_removed",
            "func_removed_elf_only",
            "func_deleted",
            "func_deleted_dwarf",
            "func_deleted_elf_fallback",
            "var_removed",
            "var_removed_elf_only",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Export the symbol again (visibility attribute, version script or .def entry), or remove its declaration and ship a new major version.",
        (
            "func_visibility_changed",
            "var_visibility_changed",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the old name exported as an alias of the new one for at least one deprecation cycle.",
        (
            "func_likely_renamed",
            "symbol_renamed_batch",
        ),
    ),
    (
        Do.REBUILD,
        "Keep each declaration bound to the symbol it had, and give a new implementation a new symbol.",
        ("symbol_rebound",),
    ),
    (
        Do.REBUILD,
        "Keep the old signature exported and add the new one under a different name, or bump the SONAME.",
        (
            "func_params_changed",
            "func_return_changed",
            "func_static_changed",
            "func_variadic_added",
            "func_variadic_removed",
            "param_pointer_level_changed",
            "return_pointer_level_changed",
            "calling_convention_changed",
            "value_abi_trait_changed",
            "struct_return_convention_changed",
            "template_param_type_changed",
            "template_return_type_changed",
        ),
    ),
    (
        Do.REBUILD,
        "Restore the qualifier or linkage, or add the new form as an overload while the old symbol stays exported.",
        (
            "func_cv_changed",
            "func_ref_qual_changed",
            "func_language_linkage_changed",
            "abi_tag_changed",
            "char8t_migration",
        ),
    ),
    (
        Do.REBUILD,
        "Do not add, remove or repurpose virtual functions in a released class; add a non-virtual function or a new interface class, or bump the SONAME.",
        (
            "func_virtual_added",
            "func_virtual_removed",
            "virtual_method_added",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Give the new pure virtual a default implementation, or add it in a new interface class that consumers opt into.",
        (
            "func_pure_virtual_added",
            "func_virtual_became_pure",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the specifier, or announce the source break and release it as a new major version.",
        (
            "func_became_final",
            "func_constexpr_removed",
            "func_virtual_noexcept_added",
            "ctor_explicit_added",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the function constexpr, or add the consteval form under a new name.",
        ("func_became_consteval",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep both the const and non-const overloads.",
        ("removed_const_overload",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep a compatible declaration, marked deprecated, until the next major version.",
        (
            "inline_function_removed",
            "hidden_friend_removed",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the default argument, or keep an overload that takes the shorter argument list.",
        ("param_default_value_removed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the pointee qualifier, or announce the source break; add an overload if both forms are needed.",
        (
            "param_pointee_qualifier_changed",
            "func_return_pointee_qualifier_added",
            "func_return_pointee_qualifier_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Confirm that no supported consumer stores this function in a pointer of the old type; mention the change in the release notes.",
        (
            "param_pointee_qualifier_added",
            "func_return_pointee_qualifier_removed",
            "func_noexcept_removed",
            "func_exception_spec_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Document the new non-overlap requirement, or drop `restrict` if callers may pass overlapping buffers.",
        ("param_restrict_added",),
    ),
    (
        Do.CHECK_USAGE,
        "Compile representative consumers against the new headers; rename the new overload if calls become ambiguous or change target.",
        (
            "overload_added",
            "overload_ambiguity_introduced",
            "overload_set_rerouted",
            "ctor_overload_ambiguity_risk",
            "ctor_explicit_removed",
            "ctor_explicit_condition_changed",
            "variable_template_pattern_changed",
            "class_template_specialization_changed",
            "function_template_specialization_added",
            "initializer_list_constructor_added",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "State the contract change in the documentation and release notes; keep the old contract if callers may rely on it.",
        (
            "func_contract_attribute_added",
            "func_contract_attribute_removed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Keep an out-of-line exported definition next to the inline one so already-linked callers still resolve it.",
        ("func_became_inline",),
    ),
    (
        Do.CHECK_USAGE,
        "Check that the base declaration it used to override still exists with the same signature.",
        ("func_override_specifier_removed",),
    ),
    (
        Do.CHECK_USAGE,
        "Avoid adding overriders that old, devirtualized callers would miss, or require consumers to rebuild.",
        (
            "func_lost_final",
            "type_lost_final",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Compile derived classes that override this function; keep the wider return type if they break.",
        ("func_return_covariant_narrowed",),
    ),
    (
        Do.CHECK_USAGE,
        "Regenerate bindings and documentation that use the old parameter name.",
        ("param_renamed",),
    ),
    (
        Do.CHECK_USAGE,
        "Check consumers for uses that depended on the exact old type, such as pointers to the function, templates and overloads.",
        ("abi_equivalent_type_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Pass such data through a C interface or an opaque handle, or state the exact toolchain and standard library consumers must use.",
        ("public_api_exposes_stl_by_value",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Confirm that no preload or interposition of this symbol is supported; restore default visibility if it is.",
        (
            "func_visibility_protected_changed",
            "protected_visibility_changed",
        ),
    ),
    (
        Do.REVIEW,
        "Check whether the new default reaches callers that omit the argument, and mention it in the release notes.",
        (
            "param_default_value_added",
            "param_default_value_changed",
            "default_argument_changed",
        ),
    ),
    (
        Do.REVIEW,
        "Mention the change in the release notes; nothing has to be fixed.",
        (
            "func_noexcept_added",
            "func_lost_inline",
            "func_override_specifier_added",
            "func_deprecated_removed",
            "var_deprecated_removed",
            "type_deprecated_removed",
            "enum_deprecated_removed",
            "field_deprecated_removed",
            "param_restrict_changed",
            "method_access_widened",
            "field_access_widened",
            "var_access_widened",
            "type_access_widened",
            "unspecified_return_now_named",
            "source_level_kind_changed",
            "type_lost_abstract",
            "field_lost_const",
        ),
    ),
    (
        Do.REVIEW,
        "Name the replacement and the planned removal version in the deprecation message.",
        (
            "func_deprecated_added",
            "var_deprecated_added",
            "type_deprecated_added",
            "enum_deprecated_added",
            "field_deprecated_added",
        ),
    ),
    (
        Do.REVIEW,
        "Confirm that callers pass a genuine `va_list`; otherwise add a separate `v`-prefixed function.",
        (
            "param_became_va_list",
            "param_lost_va_list",
        ),
    ),
    (
        Do.REVIEW,
        "Say in the release notes that consumers which folded in the old value need a rebuild.",
        (
            "var_value_changed",
            "field_default_initializer_changed",
        ),
    ),
    (
        Do.NONE,
        "Confirm that the new API is intentional and documented; once released it has to be kept.",
        (
            "func_added",
            "func_added_elf_only",
            "func_export_added",
            "var_added",
            "var_added_elf_only",
            "var_export_added",
            "type_added",
            "concept_added",
            "constant_added",
            "public_macro_added",
            "public_header_added",
            "typedef_added",
            "hidden_friend_added",
            "type_field_added_compatible",
            "union_field_added",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the access level, or offer a public accessor for the same data.",
        (
            "method_access_changed",
            "field_access_changed",
            "var_access_changed",
            "type_access_changed",
            "base_class_access_narrowed",
        ),
    ),
    (
        Do.REBUILD,
        "Keep the old variable unchanged and export the new form under a new name, or expose it through accessor functions.",
        (
            "var_type_changed",
            "var_alignment_changed",
            "var_lost_const",
            "symbol_size_changed",
            "symbol_size_changed_const_object",
            "symbol_size_changed_internal",
            "tls_var_size_changed",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the variable writable, or add a setter function and ship the change as a new major version.",
        ("var_became_const",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep a deprecated constant with the old value until the next major version.",
        ("constant_removed",),
    ),
    (
        Do.RECOMPILE,
        "Do not change released constants that consumers build in; add a new constant, or expose the value through a function.",
        (
            "constant_changed",
            "constexpr_value_changed",
            "public_macro_value_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Check for preprocessor conditions on the name, and keep the macro next to the new declaration while consumers test it.",
        ("public_constant_form_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the function usable at its old name, and forward it to the new function object, until the next major version.",
        ("cpo_kind_changed",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Publish wheels for every interpreter version you still support, or restore the abi3 build.",
        (
            "python_abi3_dropped",
            "python_abi3_floor_raised",
            "python_gil_abi_changed",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Replace the non-limited C-API call, or stop tagging the extension as abi3.",
        ("python_stable_abi_violation",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the old Python name or signature working, for example through a deprecated alias or shim, until the next major version.",
        (
            "python_api_callable_kind_changed",
            "python_api_class_removed",
            "python_api_function_removed",
            "python_api_method_removed",
            "python_api_overload_removed",
            "python_api_parameter_removed",
            "python_api_parameter_renamed",
            "python_api_parameter_kind_changed",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Give the parameter a default value so existing calls keep working.",
        (
            "python_api_default_removed",
            "python_api_parameter_added",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Confirm that the values accepted and returned at run time still match what callers expect, and update the documentation.",
        (
            "python_api_parameter_type_changed",
            "python_api_return_type_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Fix the .pyi stub so it parses, then compare again.",
        ("python_api_stub_invalid",),
    ),
    (
        Do.NONE,
        "Confirm that the new Python API is intentional and documented; once released it has to be kept.",
        (
            "python_api_class_added",
            "python_api_function_added",
            "python_api_method_added",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Add a using-declaration for the base member next to the new one, or give the new member another name.",
        ("base_member_hidden",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Deprecate the unwanted call for a release before deleting its overload, and name the replacement.",
        ("deleted_overload_added",),
    ),
    (
        Do.REBUILD,
        "Restore constinit with a constant initializer, or publish the variable under a new name.",
        ("tls_constant_initialization_lost",),
    ),
)
