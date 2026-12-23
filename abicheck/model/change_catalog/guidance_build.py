# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Guidance rows for build-flag, bundle, wheel and evidence-coverage kinds (see ``guidance.py``)."""

from __future__ import annotations

from .guidance_row import ConsumerAction as Do, GuidanceRow

ROWS: tuple[GuidanceRow, ...] = (
    (
        Do.CHECK_USAGE,
        "Restore the old flag, or tell consumers to build with the same setting.",
        (
            "exceptions_mode_changed",
            "rtti_mode_changed",
            "tls_model_changed",
            "threadsafe_statics_mode_changed",
            "enum_size_flag_changed",
            "struct_packing_mode_changed",
            "char_signedness_changed",
            "float_abi_changed",
            "stdlib_debug_mode_changed",
            "wchar_model_changed",
            "sanitizer_mode_changed",
            "abi_relevant_build_flag_changed",
            "build_option_reaches_public_symbol",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Check that vtables and typeinfo stay exported, and do not mix objects from the two build modes.",
        (
            "lto_mode_changed",
            "whole_program_vtables_mode_changed",
        ),
    ),
    (
        Do.REVIEW,
        "Compare the compiler flags of the two builds, and restore any ABI-affecting one that changed by accident.",
        (
            "toolchain_flag_drift",
            "build_context_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Use a fixed-size type in the public record, or document the build option consumers must match.",
        ("build_config_layout_hazard",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Build releases with a pinned toolchain, and review the other findings for its effects.",
        ("toolchain_version_changed",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Review the version script or .def change, and restore any export that was dropped.",
        ("link_export_policy_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the headers compatible with the old standard, or announce the new minimum in a major version.",
        ("cxx_standard_floor_raised",),
    ),
    (
        Do.CHECK_USAGE,
        "Announce the new default, and let consumers select the old one.",
        ("behavioural_default_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Declare the entity under every supported configuration, or document the configuration it needs.",
        ("api_depends_on_consumer_env",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Read the compiler error for the rejected consumer, and restore what its source relied on.",
        ("consumer_probe_rejected",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the symbol: a supplied consumer binary needs it in order to load.",
        ("consumer_required_symbol_removed",),
    ),
    (
        Do.CHECK_USAGE,
        "Build every unit of the target with the same ABI-relevant flags and defines.",
        ("compile_context_conflict",),
    ),
    (
        Do.CHECK_USAGE,
        "Generate the file deterministically, and declare the generator as a build dependency.",
        ("generated_file_dependency_unstable",),
    ),
    (
        Do.CHECK_USAGE,
        "Parse the headers with the flags of the real build (pass the compile database), then compare again.",
        (
            "header_build_context_mismatch",
            "header_parse_context_drift",
            "header_binary_context_mismatch",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Scan both sides with the same inputs, then compare again.",
        ("layer_coverage_asymmetric",),
    ),
    (
        Do.CHECK_USAGE,
        "Supply the evidence the policy requires, or relax its require_evidence setting.",
        ("evidence_required_missing",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Ship the missing library or symbol in the bundle, or rebuild the sibling that still needs it.",
        (
            "bundle_intra_dep_removed",
            "bundle_library_removed",
            "bundle_unresolved_intra_dependency",
        ),
    ),
    (
        Do.REBUILD,
        "Rebuild and release all libraries of the bundle together from one revision.",
        (
            "bundle_intra_dep_signature_changed",
            "bundle_intra_type_changed",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Release all libraries of the bundle together, with matching SONAME and version changes.",
        (
            "bundle_soname_skew",
            "bundle_intra_dep_resolved_to_different_version",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Provide debug info or headers for both libraries, so the signature can be checked.",
        ("bundle_intra_dep_signature_unverified",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Export the symbol from exactly one library of the bundle.",
        ("bundle_duplicate_provider",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Keep a forwarding export in the old library, or make consumers link the new provider directly.",
        ("bundle_provider_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Export the promised instantiation again, or remove it from the manifest in a major version.",
        ("bundle_manifest_instantiation_removed",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Export the promised symbol from the library the manifest names, or correct the manifest.",
        ("bundle_manifest_entry_unsatisfied",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Ship the component again, or announce its retirement in a major version.",
        ("support_promise_component_retired",),
    ),
    (
        Do.NONE,
        "Document the new component; once released it has to be kept.",
        (
            "support_promise_component_introduced",
            "bundle_library_added",
            "bundle_manifest_instantiation_added",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Build the wheel in a musllinux container, or fix its platform tag.",
        ("musllinux_glibc_dependency_detected",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Raise the numpy requirement in the package metadata to the version the module was built for.",
        (
            "numpy_abi_major_incompatible",
            "numpy_metadata_understates_required_version",
            "numpy_target_floor_raised",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Declare numpy as a runtime dependency with the right minimum version.",
        ("numpy_capi_consumption_added",),
    ),
    (
        Do.REVIEW,
        "Drop the numpy runtime requirement if nothing else needs it.",
        ("numpy_capi_consumption_removed",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Repair the wheel with auditwheel or delocate, so it finds its libraries relative to itself.",
        (
            "wheel_closure_dependency_violation",
            "wheel_rpath_not_portable",
        ),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Rebuild the wheel for the architecture in its tag, or correct the tag.",
        ("wheel_tag_architecture_mismatch",),
    ),
)
