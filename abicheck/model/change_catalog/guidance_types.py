# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""Guidance rows for type, field, enum, vtable and template kinds (see ``guidance.py``)."""

from __future__ import annotations

from .guidance_row import ConsumerAction as Do, GuidanceRow

ROWS: tuple[GuidanceRow, ...] = (
    (
        Do.REBUILD,
        "Keep the released layout: use reserved fields, a pimpl or a new versioned type for the new data, or bump the SONAME.",
        (
            "type_size_changed",
            "type_alignment_changed",
            "type_field_added",
            "type_field_offset_changed",
            "type_field_type_changed",
            "struct_size_changed",
            "struct_alignment_changed",
            "struct_field_offset_changed",
            "struct_field_type_changed",
            "union_field_type_changed",
            "field_bitfield_changed",
            "anon_field_changed",
            "bit_int_width_changed",
            "atomic_qualifier_changed",
            "handle_type_changed",
            "typedef_base_changed",
            "trivially_copyable_lost",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the field in place, marked deprecated, or replace it with padding of the same size and alignment under a new major version.",
        (
            "type_field_removed",
            "struct_field_removed",
            "union_field_removed",
        ),
    ),
    (
        Do.REBUILD,
        "Restore the packing attribute, or introduce a separate type with the new packing.",
        ("struct_packing_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the released aggregate kind and add a new type for the new representation.",
        ("type_kind_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the full definition public until the next major version, and provide create, destroy and accessor functions first.",
        ("type_became_opaque",),
    ),
    (
        Do.REBUILD,
        "Hide the definition again, or commit to this layout as public ABI from now on.",
        ("opaque_invariant_broken",),
    ),
    (
        Do.REBUILD,
        "Keep the base-class list, its order and its virtual-ness; use composition for new behaviour, or bump the SONAME.",
        (
            "type_base_changed",
            "base_class_position_changed",
            "base_class_offset_changed",
            "base_class_virtual_changed",
            "virtual_base_offset_changed",
            "rtti_inheritance_changed",
            "vtt_slot_count_changed",
            "vtt_entry_target_changed",
        ),
    ),
    (
        Do.REBUILD,
        "Do not add, remove or reorder virtual functions in a released class; add a new interface class, or bump the SONAME.",
        (
            "type_vtable_changed",
            "vtable_slot_count_changed",
            "vtable_thunk_offset_changed",
            "secondary_vtable_group_changed",
            "vptr_introduced",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Verify whether the caller depends on state reported after destruction through this secondary base.",
        ("secondary_destructor_entry_effect_changed",),
    ),
    (
        Do.REBUILD,
        "Keep released adjustment thunk names exported for clients that link to them. "
        "Replay virtual calls through the affected secondary base to check dispatch.",
        ("vtable_thunk_set_changed",),
    ),
    (
        Do.REBUILD,
        "Export the class's typeinfo and vtable again with default visibility.",
        ("type_visibility_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Keep vtable and typeinfo symbols exported under one identity; test dynamic_cast and exceptions across the library boundary.",
        ("vtable_symbol_identity_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep a deprecated declaration or alias for the old name until the next major version.",
        (
            "enum_member_removed",
            "enum_member_renamed",
            "field_renamed",
            "tag_type_renamed",
            "public_typedef_removed",
            "public_macro_removed",
            "std_reexport_removed",
            "experimental_removed_without_replacement",
            "concept_removed",
            "uninstantiated_template_removed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Keep an alias for the old type name until the next major version, unless the type was never meant to be public.",
        (
            "type_removed",
            "typedef_removed",
        ),
    ),
    (
        Do.REBUILD,
        "Give released enumerators fixed values and append new ones at the end; restore the old numbering.",
        ("enum_member_value_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Tell consumers not to size arrays by the sentinel, or reserve room for growth in the arrays the API exchanges.",
        ("enum_last_member_value_changed",),
    ),
    (
        Do.REBUILD,
        "Fix the underlying type explicitly to the released size.",
        ("enum_underlying_size_changed",),
    ),
    (
        Do.NONE,
        "Ask consumers with exhaustive switches to handle the new value, and confirm that it was appended at the end.",
        ("enum_member_added",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the unscoped enum, or provide constants with the old names, until the next major version.",
        ("enum_became_scoped",),
    ),
    (
        Do.CHECK_USAGE,
        "Check that no consumer relied on the scoped enum to reject integer conversions.",
        ("enum_lost_scoped",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the qualifier or specifier, or announce the source break and release it as a new major version.",
        (
            "field_became_const",
            "field_lost_mutable",
            "field_pointee_qualifier_changed",
            "type_became_final",
            "type_became_abstract",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the friend declaration, or offer a public interface for what it accessed.",
        ("class_template_friend_removed",),
    ),
    (
        Do.CHECK_USAGE,
        "Declare the released first member first again, since an initializer without a member name sets that one.",
        ("union_first_member_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the released member order, since designated initializers must follow it.",
        ("aggregate_designator_order_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Confirm that callers tolerate the changed memory-access semantics.",
        (
            "field_became_volatile",
            "field_lost_volatile",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Restore the initializer, or make every constructor set the field.",
        ("field_default_initializer_removed",),
    ),
    (
        Do.CHECK_USAGE,
        "Check consumers that derive from this type or use offsetof on it; keep the old layout properties if they do.",
        (
            "standard_layout_lost",
            "tail_padding_reuse_changed",
        ),
    ),
    (
        Do.CHECK_USAGE,
        "Declare the base-class destructor virtual in the next major version, or make it protected and non-virtual.",
        ("polymorphic_type_non_virtual_dtor",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Compare again with debug info or public headers on both sides, so the layout can be verified.",
        ("layout_unverifiable",),
    ),
    (
        Do.CHECK_DEPLOYMENT,
        "Provide debug info or build data that records the options, and compare again; build all sources with the same ones if the message names several.",
        ("layout_build_config_unverified",),
    ),
    (
        Do.REVIEW,
        "Document that the field is now in use, and make the library accept zero or uninitialized values from old callers.",
        ("used_reserved_field",),
    ),
    (
        Do.REVIEW,
        "Version the message or structure that uses this array if both element types can meet at run time.",
        ("flexible_array_member_changed",),
    ),
    (
        Do.REVIEW,
        "Confirm that changing the field through a const object is intended and thread-safe.",
        ("field_became_mutable",),
    ),
    (
        Do.REVIEW,
        "Nothing to fix; exclude the version sentinel from the public contract if it adds noise.",
        ("typedef_version_sentinel",),
    ),
    (
        Do.REBUILD,
        "Keep exporting the old instantiation next to the new one, or restore the old template argument.",
        (
            "default_template_arg_changed",
            "instantiation_missing_from_binary",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Give the new template parameter a default, or publish the new form as a separate template.",
        ("mandatory_template_param_added",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the old template parameters and add only defaulted ones or a pack after them, or publish the new form under a new name.",
        ("template_parameter_list_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep the class an aggregate and offer the new way to build it as a factory function.",
        ("aggregate_initialization_lost",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the old default, or add a new alias for the new one, so existing spellings keep their meaning.",
        ("template_param_default_changed",),
    ),
    (
        Do.CHANGE_SOURCE,
        "Restore the looser constraint, or put the stricter one on a new concept or overload.",
        ("concept_tightened",),
    ),
    (
        Do.CHECK_USAGE,
        "Compile representative consumers against the new headers, and list what they must change in the release notes.",
        (
            "concept_constraint_changed",
            "deduction_guide_set_changed",
            "static_assert_changed",
        ),
    ),
    (
        Do.CHANGE_SOURCE,
        "Keep an overload that accepts the old argument types.",
        ("header_only_function_params_changed",),
    ),
    (
        Do.REBUILD,
        "Keep the renamed member available to old inline code, or move the accessor out of line and bump the SONAME.",
        ("inline_body_references_renamed_member",),
    ),
    (
        Do.REBUILD,
        "Move the internal type or function out of the public interface (pimpl, opaque pointer), or treat it as public ABI and keep it stable.",
        (
            "internal_type_leaks_via_public_api",
            "internal_template_leaks_via_public_api",
            "internal_symbol_required_by_public_api",
        ),
    ),
    (
        Do.REBUILD,
        "Keep the previous inline namespace and its symbols exported next to the new one, or bump the SONAME.",
        (
            "inline_namespace_moved",
            "inline_namespace_version_bumped",
        ),
    ),
    (
        Do.NONE,
        "Document the stable name, and say when the experimental alias goes away.",
        ("experimental_graduated",),
    ),
    (
        Do.REBUILD,
        "Restore the released tag value and assign a new unused one; provide a migration for data already saved.",
        ("serialization_tag_changed",),
    ),
    (
        Do.CHECK_USAGE,
        "Give the type or lambda a name, or keep it out of exported signatures.",
        ("unnamed_type_in_public_abi",),
    ),
    (
        Do.REBUILD,
        "Keep the operator delete[] signature, or release it as an ABI break that needs every array user rebuilt.",
        ("array_cookie_changed",),
    ),
    (
        Do.REBUILD,
        "Keep the signedness of the underlying type, or add a new enum with the new type.",
        ("enum_underlying_signedness_changed",),
    ),
)
