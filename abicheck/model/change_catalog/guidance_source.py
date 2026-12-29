# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Guidance rows for source-replay, source-graph, surface and Fortran/module kinds (see ``guidance.py``)."""

from __future__ import annotations

from .guidance_row import ConsumerAction as Do, GuidanceRow

ROWS: tuple[GuidanceRow, ...] = (
    (
        Do.CHANGE_SOURCE,
        "Keep a header under the old name that includes the new one.",
        ("public_header_removed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the include, or announce which header clients must now name.",
        ("public_include_removed", "foreign_include_removed"),
    ),
    (
        Do.CHECK_USAGE,
        "Hide the symbol, or declare it in a public header if it is meant to be API.",
        (
            "exported_not_public",
            "rtti_for_internal_type",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Export the declared symbol, or remove the declaration from the public header.",
        (
            "public_not_exported",
            "source_decl_binary_symbol_mismatch",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Install the private header, or keep its types out of the public interface.",
        ("private_header_leak",),
    ),
    (
        Do.CHECK_USAGE,
        "Remove the dependency on the internal entity, or make that entity public and stable.",
        (
            "public_to_internal_dependency",
            "public_api_internal_dependency_added",
            "public_api_internal_type_renamed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Confirm that the declaration entered or left the public headers on purpose.",
        (
            "public_reachability_changed",
            "include_graph_public_header_drift",
            "exported_symbol_source_owner_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Check the public signatures that use this entity in its new role.",
        ("public_dependency_role_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Ask consumers to rebuild, since they compiled the old body into their own code.",
        (
            "inline_body_changed",
            "template_body_changed",
            "public_consumer_compiled_dependency_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Replay callers compiled against the old variadic argument contract.",
        ("source_variadic_read_type_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Check callers that rely on parameter ownership, write lengths or callback counts.",
        ("source_parameter_effect_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Check whether callers rely on the previously selected member.",
        ("source_member_pointer_target_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Verify that callers can still use the function after the reported call sequence.",
        ("source_scalar_history_return_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Test calls through this virtual function with the new set of overriders.",
        ("public_virtual_dispatch_set_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Review what changed in the generated header, and keep released settings stable.",
        (
            "generated_header_changed",
            "generated_header_reaches_public_api",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Keep one definition of the type for all translation units and build configurations.",
        (
            "odr_source_conflict",
            "odr_type_variant",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Compare again with the sources that built this binary.",
        (
            "source_binary_provenance_mismatch",
            "source_surface_dso_mismatch",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Collect source facts for both sides again with the same abicheck version and inputs.",
        ("source_fact_coverage_incomplete",),
    ),
    (
        Do.CHECK_USAGE,
        "Check that the declaration still binds to the intended symbol, for example its asm label, namespace or linkage.",
        ("source_to_binary_mapping_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Compare the two declarations by hand; report the collision if they are unrelated.",
        ("identity_collision_detected",),
    ),
    (
        Do.CHECK_USAGE,
        "Confirm the rename or move; keep the old name or include path working if consumers use it.",
        (
            "declaration_moved",
            "declaration_renamed",
            "declaration_identity_reconciled",
            "declaration_identity_reconciled_unresolved",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Compile a client that uses the macro against both headers and compare what it does; ask consumers to rebuild if the difference is meant.",
        ("public_macro_expansion_changed",),
    ),
    (
        Do.NONE,
        "Nothing to fix: a new release has a new version number.",
        ("public_macro_version_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Compare the before and after values, and decide whether consumers can observe the difference.",
        ("unclassified_surface_change",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Ship the added dependency with the library, or link it statically.",
        ("target_dependency_added",),
    ),
    (
        Do.CHECK_USAGE,
        "Supply source or graph evidence that proves the change unreachable, or relax the rule's reachability setting.",
        ("suppression_reachability_unknown",),
    ),
    (
        Do.CHECK_USAGE,
        "Fix the public break, or suppress it explicitly by symbol if it is accepted.",
        ("suppression_would_hide_public_break",),
    ),
    (
        Do.REVIEW,
        "Supply evidence that covers the suppressed changes, or narrow the suppression rule.",
        ("graph_coverage_insufficient_for_suppression",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the old alias and add a new one for the new type.",
        ("public_typedef_target_changed",),
    ),
    (
        Do.REVIEW,
        "Declare the new exports in public headers, or hide them.",
        ("undocumented_export_ratio_increased",),
    ),
    (
        Do.REVIEW,
        "Pass the headers that declare these exports, or hide the exports.",
        ("unresolved_export_ratio_increased",),
    ),
    (
        Do.REVIEW,
        "Fix the side whose sources were not all read, or capture it again with this version, so dependency roles can be compared.",
        ("public_dependency_role_unknown",),
    ),
    (
        Do.REVIEW,
        "Test the behaviour behind this entry point; its implementation path changed.",
        ("call_graph_public_entry_reachability_changed",),
    ),
    (
        Do.NONE,
        "Nothing to fix: the individual changes are reported and graded separately.",
        (
            "public_surface_grew",
            "public_surface_shrank",
        ),
    ),
    (
        Do.NONE,
        "Nothing to fix: this records that the two declarations are the same entity.",
        (
            "declaration_coordinates_shifted",
            "declaration_identity_unchanged",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the old Fortran name, components or argument list available until the next major version.",
        (
            "fortran_module_name_removed",
            "fortran_module_procedure_changed",
            "fortran_module_record_components_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Compile Fortran callers of this generic, and check which specific procedure each call selects.",
        ("fortran_module_generic_members_changed",),
    ),
    (
        Do.NONE,
        "Document the new module name; once released it has to be kept.",
        ("fortran_module_name_added",),
    ),
    (
        Do.CHECK_USAGE,
        "Compile importers of this module, and restore the export if they lose or gain names by accident.",
        (
            "module_declaration_visibility_changed",
            "module_reexport_removed",
            "module_reexport_added",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the using-declaration, or announce which qualified name consumers should use.",
        ("using_declaration_removed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Export the entity from the module again, or announce which module exports it now.",
        ("module_export_removed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the alias pointing at the old namespace, or announce the new qualification.",
        ("namespace_alias_changed",),
    ),
)
