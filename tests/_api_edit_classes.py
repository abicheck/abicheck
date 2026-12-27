"""The classes of ``abiforge.model.edit_model_api``, listed a second time.

``tests/test_edit_corpus_edit_axis.py`` compares the model with this list, so a
class cannot leave the denominator unless both are edited.
"""

from __future__ import annotations

API_CLASSES: dict[str, set[str]] = {
    construct: set(classes.split())
    for construct, classes in {
        "method": """
            method_added method_removed method_renamed nonpublic_method_added
            nonpublic_method_removed overload_added overload_removed param_added
            param_added_defaulted param_removed param_retyped param_reference_change
            param_pointee_cv param_renamed default_argument_added
            default_argument_removed default_argument_changed return_retyped
            return_cv_ref_change const_added const_removed ref_qualifier_change
            static_added static_removed access_narrowed access_widened noexcept_added
            noexcept_removed became_inline became_out_of_line became_template
            lost_template deleted undeleted constexpr_change declaration_text_only
            object_parameter_explicit
        """,
        "special_member": """
            ctor_overload_added ctor_first_added ctor_removed ctor_param_added
            ctor_param_added_defaulted ctor_param_retyped ctor_access_narrowed
            ctor_became_inline ctor_became_out_of_line ctor_defaulted
            ctor_noexcept_change ctor_text_only explicit_added explicit_removed
            initializer_list_ctor_added default_ctor_lost copy_deleted move_added
            move_removed copy_made_nontrivial assignment_added assignment_removed
            dtor_added dtor_removed dtor_access_narrowed dtor_exception_spec_change
            conversion_added conversion_removed conversion_retyped
            conversion_explicit_added explicit_condition_changed copy_enabled
        """,
        "operator_function": """
            operator_added operator_removed member_operator_added
            member_operator_removed member_became_free free_became_member
            comparison_from_spaceship allocation_function_change
            literal_operator_added literal_operator_removed
        """,
        "class": """
            final_added final_removed field_access_narrowed field_access_widened
            field_mutable_change field_cv_change member_initializer_added
            member_initializer_changed member_initializer_removed nested_type_added
            nested_type_removed class_key_change standard_layout_lost friend_class_added
            friend_class_removed became_abstract base_member_hidden attribute_change
        """,
        "static_member": """
            static_member_added static_member_removed static_member_retyped
            static_member_value_changed static_member_became_constexpr
            static_member_lost_constexpr static_member_cv_change
            static_member_access_narrowed static_member_access_widened
        """,
        "inline_function": """
            inline_added inline_removed inline_signature_changed inline_body_changed
            inline_body_refactored inline_calls_new_export constexpr_added
            constexpr_removed consteval_added consteval_removed
            became_function_object deduced_result_changed
        """,
        "header_constant": """
            macro_added macro_removed macro_value_changed macro_type_changed
            macro_respelled macro_became_constant function_macro_added
            function_macro_removed function_macro_params_changed
            function_macro_body_changed macro_form_changed macro_became_function
            macro_hides_declaration
        """,
        "callback": """
            callback_param_added callback_param_removed callback_param_retyped
            callback_param_pointee_cv callback_return_changed callback_variadic_change
            callback_noexcept_change callback_convention_change callback_typedef_added
            callback_typedef_removed ops_slot_appended ops_slot_inserted
            ops_slot_removed ops_slot_signature_changed ops_reserved_slot_used
        """,
        "union": """
            union_member_added_absorbed union_member_added_grows
            union_member_removed_absorbed union_member_removed_shrinks
            union_member_retyped_same_size union_member_resized union_member_renamed
            union_member_reordered union_packing_change union_added union_removed
            union_opaque
        """,
        "anonymous_member": """
            anonymous_member_added anonymous_member_removed fields_grouped_in_anonymous
            anonymous_became_named anonymous_union_grew
        """,
        "forward_declaration": """
            forward_added forward_removed tag_renamed handle_retargeted
        """,
        "concept": """
            concept_added concept_removed concept_tightened concept_relaxed
            constraint_added member_constraint_added member_constraint_removed
        """,
        "hidden_friend": """
            friend_function_added friend_function_removed friend_became_namespace_scope
        """,
        "using_declaration": """
            using_added using_removed inheriting_ctor_removed using_directive_removed
            namespace_alias_added namespace_alias_removed namespace_alias_retargeted
            entity_moved_with_using using_directive_added using_enum_added
            using_enum_removed
        """,
        "inline_namespace": """
            inline_namespace_bumped inline_namespace_added inline_namespace_removed
            namespace_lost_inline old_version_kept
        """,
        "deprecation": """
            deprecated_added deprecated_removed
        """,
        "attribute": """
            nodiscard_added nodiscard_removed noreturn_added noreturn_removed
            format_added value_attribute_added allocation_attribute_change
            abi_tag_change
        """,
        "coroutine": """
            promise_layout_changed promise_interface_changed awaiter_changed
        """,
        "header_file": """
            header_added header_removed include_added include_removed
            declaration_became_conditional
        """,
    }.items()
}

TEMPLATE_MORE: set[str] = set(
    """
    function_template_overloaded function_template_signature_changed
    parameter_pack_change alias_template_changed alias_template_added
    alias_template_removed partial_specialization_added
    partial_specialization_removed variable_template_changed member_template_added
    member_template_removed class_template_member_removed
    class_template_layout_changed extern_template_added extern_template_removed
    deduction_guide_changed static_assert_added static_assert_removed
    """.split()
)
