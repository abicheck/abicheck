"""Edit classes of the declarations a public C or C++ header is mostly made of.

``abiforge.model.edit_model`` split records, enums, free functions, virtual
functions, variables, typedefs and templates. The survey of released headers
(``research/standard-space/release-edits``) showed that most edits releases
make fall outside it: member functions, constructors, macros, callback types,
static members and the names a header offers. This module splits those.

Like its parent it says what an edit *is*, by the rule of the language or the
platform ABI that decides its effect, and it imports nothing from the operator
registry. ``FAMILIES`` groups the constructs the way
``abiforge.model.api_basis`` and ``formal/lean/AbiLean/ApiBasis`` are divided.
"""

from __future__ import annotations

_Split = tuple[tuple[str, str], ...]

# A non-virtual member function. Itanium C++ ABI 5.1.4: its symbol carries the
# class, the name, the parameters, cv and ref qualifiers. It does not carry
# static, access, noexcept, the return type or default arguments.
METHOD: _Split = (
    ("method_added", "a member function is added"),
    ("method_removed", "a public member function is removed"),
    ("method_renamed", "a member function is renamed"),
    ("nonpublic_method_added", "a private or protected member function is added"),
    ("nonpublic_method_removed", "a private member function no client can name goes"),
    ("overload_added", "an overload is added beside a member function"),
    ("overload_removed", "one overload of a member function is removed"),
    ("param_added", "a parameter without a default is added"),
    ("param_added_defaulted", "a trailing parameter with a default is added"),
    ("param_removed", "a parameter is removed"),
    ("param_retyped", "a parameter's type changes"),
    ("param_reference_change", "a parameter moves between T, const T & and T &&"),
    ("param_pointee_cv", "a parameter's pointee gains or loses const"),
    ("param_renamed", "a parameter is renamed"),
    ("default_argument_added", "a parameter gains a default argument"),
    ("default_argument_removed", "a parameter loses its default argument"),
    ("default_argument_changed", "a default argument's value changes"),
    ("return_retyped", "the return type changes"),
    ("return_cv_ref_change", "the result moves between T, T & and const T &"),
    ("const_added", "the member function becomes const"),
    ("const_removed", "the member function stops being const"),
    ("ref_qualifier_change", "a & or && qualifier is added or removed"),
    ("static_added", "the member function becomes static"),
    ("static_removed", "the member function stops being static"),
    ("access_narrowed", "the member function leaves the public interface"),
    ("access_widened", "the member function becomes public"),
    ("noexcept_added", "noexcept is added"),
    ("noexcept_removed", "noexcept is removed"),
    ("became_inline", "the definition moves into the class body"),
    ("became_out_of_line", "an in-class definition moves into the library"),
    ("became_template", "the member function becomes a member template"),
    ("lost_template", "a member template becomes an ordinary member function"),
    ("deleted", "the member function is declared deleted"),
    ("undeleted", "a deleted member function gets a definition"),
    ("constexpr_change", "constexpr is added or removed"),
    ("declaration_text_only", "a type is spelled another way, the type unchanged"),
    ("object_parameter_explicit", "the object parameter is declared (this S &self)"),
)

# Constructors, destructors, assignment, conversions ([special], [class.conv]).
SPECIAL_MEMBER: _Split = (
    ("ctor_overload_added", "a constructor is added beside another"),
    ("ctor_first_added", "a class without constructors gets one: no longer aggregate"),
    ("ctor_removed", "a constructor is removed"),
    ("ctor_param_added", "a constructor gains a parameter without a default"),
    ("ctor_param_added_defaulted", "a constructor gains a defaulted parameter"),
    ("ctor_param_retyped", "a constructor's parameter type changes"),
    ("ctor_access_narrowed", "a constructor stops being public"),
    ("ctor_became_inline", "a constructor's definition moves into the class"),
    ("ctor_became_out_of_line", "a constructor's definition moves into the library"),
    ("ctor_defaulted", "a user-provided constructor becomes = default in the class"),
    ("ctor_noexcept_change", "a constructor gains or loses noexcept"),
    ("ctor_text_only", "a constructor's types or parameter names are respelled"),
    ("explicit_added", "a converting constructor becomes explicit"),
    ("explicit_removed", "an explicit constructor becomes converting"),
    ("initializer_list_ctor_added", "a std::initializer_list constructor is added"),
    ("default_ctor_lost", "default construction goes away"),
    ("copy_deleted", "copying is deleted"),
    ("copy_enabled", "a deleted copy constructor is declared again"),
    ("move_added", "a move constructor is added beside a copy constructor"),
    ("move_removed", "a declared move constructor is removed"),
    ("copy_made_nontrivial", "a user-provided copy constructor is declared"),
    ("assignment_added", "a user-provided assignment operator is declared"),
    ("assignment_removed", "assignment is deleted or made inaccessible"),
    ("dtor_added", "a user-provided destructor is declared"),
    ("dtor_removed", "a user-provided destructor goes back to implicit"),
    ("dtor_access_narrowed", "the destructor stops being public"),
    ("dtor_exception_spec_change", "the destructor may throw, or no longer may"),
    ("conversion_added", "a conversion function is added"),
    ("conversion_removed", "a conversion function is removed"),
    ("conversion_retyped", "a conversion function converts to another type"),
    ("conversion_explicit_added", "a conversion function becomes explicit"),
    ("explicit_condition_changed", "the condition of explicit(...) changes"),
)

OPERATOR_FUNCTION: _Split = (
    ("operator_added", "a non-member operator is added"),
    ("operator_removed", "a non-member operator is removed"),
    ("member_operator_added", "a member operator is added"),
    ("member_operator_removed", "a member operator is removed"),
    ("member_became_free", "a member operator becomes a non-member"),
    ("free_became_member", "a non-member operator becomes a member"),
    ("comparison_from_spaceship", "relational operators are replaced by <=>"),
    (
        "allocation_function_change",
        "a class operator new or delete is added or removed",
    ),
    ("literal_operator_added", "a user-defined literal suffix is added"),
    ("literal_operator_removed", "a user-defined literal suffix is removed"),
)

# What a class definition says beside its functions and its layout.
CLASS: _Split = (
    ("final_added", "the class becomes final"),
    ("final_removed", "the class stops being final"),
    ("field_access_narrowed", "a data member leaves the public interface"),
    ("field_access_widened", "a data member becomes public"),
    ("field_mutable_change", "a data member gains or loses mutable"),
    ("field_cv_change", "a data member of a class gains or loses const or volatile"),
    ("member_initializer_added", "a data member gets a default initializer"),
    ("member_initializer_changed", "a default member initializer's value changes"),
    ("member_initializer_removed", "a default member initializer is removed"),
    ("nested_type_added", "a nested type is added"),
    ("nested_type_removed", "a nested type is removed"),
    ("class_key_change", "struct is respelled class, or the reverse"),
    ("standard_layout_lost", "the class stops being standard layout"),
    ("friend_class_added", "a friend class or function declaration is added"),
    ("friend_class_removed", "a friend class or function declaration is removed"),
    ("became_abstract", "the class gets a pure virtual function"),
    ("base_member_hidden", "a new member hides an inherited one"),
    ("attribute_change", "a class attribute is added or removed"),
)

STATIC_MEMBER: _Split = (
    ("static_member_added", "a static data member is added"),
    ("static_member_removed", "a static data member is removed"),
    ("static_member_retyped", "a static data member's type changes"),
    ("static_member_value_changed", "a static constant's in-class value changes"),
    ("static_member_became_constexpr", "a static const member becomes constexpr"),
    ("static_member_lost_constexpr", "a constexpr member moves out of line"),
    ("static_member_cv_change", "a static data member gains or loses const"),
    ("static_member_access_narrowed", "a static data member leaves the interface"),
    ("static_member_access_widened", "a static data member becomes public"),
)

INLINE_FUNCTION: _Split = (
    ("inline_added", "a header-only function is added"),
    ("inline_removed", "a header-only function is removed"),
    ("inline_signature_changed", "a header-only function's signature changes"),
    ("inline_body_changed", "a header-only function computes something else"),
    ("inline_body_refactored", "a header-only body is respelled, its value unchanged"),
    ("inline_calls_new_export", "a header-only body starts calling a new export"),
    ("constexpr_added", "a header-only function becomes constexpr"),
    ("constexpr_removed", "a header-only function stops being constexpr"),
    ("consteval_added", "a header-only function becomes consteval"),
    ("consteval_removed", "a consteval function becomes constexpr or ordinary"),
    ("became_function_object", "a function becomes an object with a call operator"),
    ("deduced_result_changed", "the body gives a deduced return type another type"),
)

OBJECT_CONSTANT: _Split = (
    ("macro_added", "an object-like macro is added"),
    ("macro_removed", "an object-like macro is removed"),
    ("macro_value_changed", "an object-like macro's value changes"),
    ("macro_type_changed", "a macro keeps its value and changes its type"),
    ("macro_respelled", "a macro is respelled, value and type unchanged"),
    ("macro_became_constant", "a macro becomes an enumerator or a const object"),
    ("function_macro_added", "a function-like macro is added"),
    ("function_macro_removed", "a function-like macro is removed"),
    ("function_macro_params_changed", "a function-like macro's arity changes"),
    ("function_macro_body_changed", "a function-like macro expands differently"),
    ("macro_form_changed", "an object-like macro becomes function-like or back"),
    ("macro_became_function", "a function-like macro becomes a function"),
    ("macro_hides_declaration", "a new macro takes the name of a declaration"),
)

# A function pointer type: a typedef, a parameter or a member of an ops table.
CALLBACK: _Split = (
    ("callback_param_added", "the callback type gains a parameter"),
    ("callback_param_removed", "the callback type loses a parameter"),
    ("callback_param_retyped", "a callback parameter's type changes"),
    (
        "callback_param_pointee_cv",
        "a callback parameter's pointee gains or loses const",
    ),
    ("callback_return_changed", "the callback's return type changes"),
    ("callback_variadic_change", "the callback becomes variadic or stops being"),
    ("callback_noexcept_change", "the callback type gains or loses noexcept"),
    ("callback_convention_change", "the callback's calling convention changes"),
    ("callback_typedef_added", "a callback typedef is added"),
    ("callback_typedef_removed", "a callback typedef is removed"),
    ("ops_slot_appended", "a function pointer is added at the end of an ops table"),
    ("ops_slot_inserted", "a function pointer is added inside an ops table"),
    ("ops_slot_removed", "a function pointer leaves an ops table"),
    ("ops_slot_signature_changed", "an ops table member's signature changes"),
    ("ops_reserved_slot_used", "a reserved slot becomes a function pointer"),
)

UNION: _Split = (
    ("union_member_added_absorbed", "a member is added, size and alignment unchanged"),
    ("union_member_added_grows", "an added member grows or realigns the union"),
    ("union_member_removed_absorbed", "a member goes, size and alignment unchanged"),
    ("union_member_removed_shrinks", "a removed member shrinks or realigns the union"),
    ("union_member_retyped_same_size", "a member's type changes, not the union's size"),
    ("union_member_resized", "a member's size change moves the union's size"),
    ("union_member_renamed", "a union member is renamed"),
    ("union_member_reordered", "union members swap declaration order"),
    ("union_packing_change", "the union's packing changes"),
    ("union_added", "a union is added"),
    ("union_removed", "a union is removed"),
    ("union_opaque", "the union's definition is withdrawn"),
)

ANONYMOUS_MEMBER: _Split = (
    ("anonymous_member_added", "a member is added inside an anonymous struct or union"),
    ("anonymous_member_removed", "a member leaves an anonymous struct or union"),
    ("fields_grouped_in_anonymous", "plain fields are wrapped, no offset moves"),
    ("anonymous_became_named", "an anonymous member gets a name"),
    ("anonymous_union_grew", "a wider alternative grows an anonymous union"),
)

FORWARD_DECLARATION: _Split = (
    ("forward_added", "an incomplete type is declared"),
    ("forward_removed", "a declared incomplete type is removed"),
    ("tag_renamed", "an opaque type's tag is renamed behind the same typedef"),
    ("handle_retargeted", "an opaque handle names another incomplete type"),
)

CONCEPT: _Split = (
    ("concept_added", "a concept is added"),
    ("concept_removed", "a concept is removed"),
    ("concept_tightened", "a concept or constraint accepts fewer types"),
    ("concept_relaxed", "a concept or constraint accepts more types"),
    ("constraint_added", "a class template that took any type gets a constraint"),
    ("member_constraint_added", "a member of a class template gets a constraint"),
    ("member_constraint_removed", "a member of a class template loses its constraint"),
)

HIDDEN_FRIEND: _Split = (
    ("friend_function_added", "a friend function defined in a class is added"),
    ("friend_function_removed", "a friend function defined in a class is removed"),
    ("friend_became_namespace_scope", "a hidden friend becomes visible by its name"),
)

USING_DECLARATION: _Split = (
    ("using_added", "a using-declaration is added"),
    ("using_removed", "a using-declaration is removed"),
    ("inheriting_ctor_removed", "using Base::Base is removed"),
    ("using_directive_added", "a using-directive is added"),
    ("using_directive_removed", "a using-directive is removed"),
    ("namespace_alias_added", "a namespace alias is added"),
    ("namespace_alias_removed", "a namespace alias is removed"),
    ("namespace_alias_retargeted", "a namespace alias names another namespace"),
    ("entity_moved_with_using", "an entity moves and a using keeps the old name"),
    ("using_enum_added", "a using-enum-declaration is added"),
    ("using_enum_removed", "a using-enum-declaration is removed"),
)

INLINE_NAMESPACE: _Split = (
    ("inline_namespace_bumped", "the inline namespace gets another name"),
    ("inline_namespace_added", "declarations move into a new inline namespace"),
    ("inline_namespace_removed", "declarations leave an inline namespace"),
    ("namespace_lost_inline", "a versioned namespace stops being inline"),
    (
        "old_version_kept",
        "a new inline version is added and the old one still exported",
    ),
)

DEPRECATION: _Split = (
    ("deprecated_added", "a declaration becomes deprecated"),
    ("deprecated_removed", "a declaration stops being deprecated"),
)

ATTRIBUTE: _Split = (
    ("nodiscard_added", "nodiscard or warn_unused_result is added"),
    ("nodiscard_removed", "nodiscard or warn_unused_result is removed"),
    ("noreturn_added", "a function is declared not to return"),
    ("noreturn_removed", "a function may return again"),
    ("format_added", "a printf-style format check is added"),
    ("value_attribute_added", "const or pure lets a caller drop calls"),
    ("allocation_attribute_change", "malloc, alloc_size or ownership is changed"),
    ("abi_tag_change", "an ABI tag is added to or removed from a declaration"),
)

# [dcl.fct.def.coroutine]: what a coroutine's return type and what it awaits say.
COROUTINE: _Split = (
    ("promise_layout_changed", "the promise type's data members change"),
    ("promise_interface_changed", "the promise type takes another co_return"),
    ("awaiter_changed", "an awaitable gives another type or value"),
)

# What a header file offers beside the declarations it writes.
HEADER_FILE: _Split = (
    ("header_added", "a public header file is added"),
    ("header_removed", "a public header file is removed or renamed"),
    ("include_added", "the header starts including another one"),
    ("include_removed", "the header stops including another one"),
    (
        "declaration_became_conditional",
        "a declaration is kept only for clients that define a macro",
    ),
)

#: Template edits beyond ``edit_model``'s list, which covers a parameter list,
#: instantiations and explicit specializations.
TEMPLATE_MORE: _Split = (
    ("function_template_overloaded", "a function template overload is added"),
    ("function_template_signature_changed", "a function template's parameters change"),
    ("parameter_pack_change", "a template parameter becomes a pack, or stops being"),
    ("alias_template_changed", "an alias template names another type"),
    ("alias_template_added", "an alias template is added"),
    ("alias_template_removed", "an alias template is removed"),
    ("partial_specialization_added", "a partial specialization is added"),
    ("partial_specialization_removed", "a partial specialization is removed"),
    ("variable_template_changed", "a variable template's value changes"),
    ("member_template_added", "a member template is added"),
    ("member_template_removed", "a member template is removed"),
    ("class_template_member_removed", "a class template loses a member function"),
    ("class_template_layout_changed", "a class template's data members change"),
    ("extern_template_added", "an instantiation is declared extern"),
    ("extern_template_removed", "an extern instantiation declaration is removed"),
    ("deduction_guide_changed", "a deduction guide is added, removed or retargeted"),
    ("static_assert_added", "a template asserts what it took before"),
    ("static_assert_removed", "a template no longer asserts something"),
)

#: The constructs this module splits.
SPLITS: dict[str, _Split] = {
    "method": METHOD,
    "special_member": SPECIAL_MEMBER,
    "operator_function": OPERATOR_FUNCTION,
    "class": CLASS,
    "static_member": STATIC_MEMBER,
    "inline_function": INLINE_FUNCTION,
    "header_constant": OBJECT_CONSTANT,
    "callback": CALLBACK,
    "union": UNION,
    "anonymous_member": ANONYMOUS_MEMBER,
    "forward_declaration": FORWARD_DECLARATION,
    "concept": CONCEPT,
    "hidden_friend": HIDDEN_FRIEND,
    "using_declaration": USING_DECLARATION,
    "inline_namespace": INLINE_NAMESPACE,
    "deprecation": DEPRECATION,
    "attribute": ATTRIBUTE,
    "coroutine": COROUTINE,
    "header_file": HEADER_FILE,
}

#: Classes of a construct both languages have that only C++ can spell.
CXX_ONLY: frozenset[str] = frozenset(
    {
        "inline_function/constexpr_added",
        "inline_function/constexpr_removed",
        "callback/callback_noexcept_change",
        "inline_function/consteval_added",
        "inline_function/consteval_removed",
        "inline_function/became_function_object",
        "inline_function/deduced_result_changed",
        "attribute/abi_tag_change",
    }
)

#: The work split shared by the generator, the proofs and the checker replay.
FAMILIES: dict[str, tuple[str, ...]] = {
    "methods": ("method",),
    "special": ("special_member", "operator_function"),
    "constants": ("header_constant", "variable", "static_member", "inline_function"),
    "ctypes": (
        "callback",
        "union",
        "anonymous_member",
        "forward_declaration",
        "typedef",
    ),
    "layout": (
        "struct",
        "inheritance",
        "class_virtual",
        "enum",
        "enum_fixed_underlying",
        "enum_class",
        "function",
    ),
    "templates": ("template", "concept"),
    "names": (
        "class",
        "hidden_friend",
        "using_declaration",
        "inline_namespace",
        "deprecation",
        "attribute",
        "header_file",
    ),
    "coroutines": ("coroutine",),
}
