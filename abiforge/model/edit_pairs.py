"""Which two edit classes of one release can interact.

A release makes many edits at once. The outcome of two edits is the worse of
the two single outcomes unless one client expression depends on both; that is
proved for every interface (``AbiLean.ApiBasis.Composition``). So the pairs that
need a cell of their own are the ones that share a *use form*: something a
client writes, whose answer both edits can change.

``USES`` lists the use forms, and ``alters`` says which of them an edit class
can change, by the rules that decide each: what a mangled name holds, what a
call passes, what a member's offset depends on, which declarations overload
resolution or name lookup considers. A type is part of every declaration
written with it, so an edit of a type alters the calls and the members that use
it. Nothing here names an operator, a fixture or a finding.

An edit that only adds a declaration changes no old expression by itself
(``Interface.added_declarations``). It interacts with an edit after which an old
name or call finds nothing, or something else, and the new declaration may be
found instead: an alias after a rename, an overload that catches the calls of a
removed one (``withdraws``). Two additions do not interact.
"""

from __future__ import annotations

from functools import cache
from itertools import combinations_with_replacement

from abiforge.model.edit_model import EDIT_MODEL, all_model_classes

#: Use form -> what the client writes.
USES: dict[str, str] = {
    "record": "makes a record or reads a member of it",
    "union": "makes a union or reads an alternative",
    "function": "calls a free function",
    "method": "calls a member function",
    "special": "constructs, copies, converts, assigns or destroys an object",
    "operator": "applies an overloaded operator",
    "virtual": "calls through a vtable, or derives from the class",
    "inline": "calls a function the header defines",
    "callback": "passes or stores a function pointer",
    "constant": "reads a macro, an enumerator or an in-class constant",
    "object": "reads an exported object or a static data member",
    "type": "names a type, a namespace or a member type",
    "template": "names a specialization",
}

#: The use forms that contain a call: what a signature is written with counts.
_CALLS = ("function", "method", "special", "operator", "virtual", "inline", "callback")
#: What the size and alignment of a type decide: members, objects, by-value calls.
_SIZE = ("record", "union", "object", *_CALLS, "template")
#: What a type's name decides: everything written with it.
_NAMED = ("type", *_SIZE)

#: Classes that change no expression at all: another spelling of the same
#: declaration, or a fact only a warning reads. The law covers every pair of one.
INERT: frozenset[str] = frozenset(
    {
        # No client can name it (``Methods.used_is_public``).
        "method/nonpublic_method_removed",
        "method/param_renamed",
        "method/declaration_text_only",
        "special_member/ctor_text_only",
        "function/param_renamed",
        "function/declaration_text_only",
        "function/param_qualifier_change",
        "struct/declaration_text_only",
        "typedef/respelled",
        "class/class_key_change",
        "class/attribute_change",
        "class_virtual/override_specifier_change",
        "header_constant/macro_respelled",
        "inline_function/inline_body_refactored",
        "deprecation/deprecated_added",
        "deprecation/deprecated_removed",
        "attribute/nodiscard_added",
        "attribute/nodiscard_removed",
        "attribute/noreturn_added",
        "attribute/noreturn_removed",
        "attribute/format_added",
        "attribute/value_attribute_added",
        "attribute/allocation_attribute_change",
        "function/attribute_change",
    }
)

#: What a construct's edits alter unless ``_CLASS_ALTERS`` says otherwise.
_CONSTRUCT_ALTERS: dict[str, tuple[str, ...]] = {
    # A member edit moves members and changes how the record is passed.
    "struct": _SIZE,
    "inheritance": ("method", *_SIZE),
    "class_virtual": ("virtual",),
    "enum": ("constant",),
    "enum_fixed_underlying": ("constant",),
    "enum_class": ("constant",),
    # A header-defined function calls exported ones.
    "function": ("function", "inline"),
    "variable": ("object",),
    "typedef": _NAMED,
    "template": ("template",),
    # A member function may be virtual: the same edit then changes its slot.
    "method": ("method", "virtual"),
    "special_member": ("special",),
    "operator_function": ("operator",),
    "class": ("record",),
    "static_member": ("object", "constant"),
    "inline_function": ("inline",),
    # A macro is an array bound, a default argument, another macro's body.
    "header_constant": ("constant", "record", "function", "inline"),
    "callback": ("callback", "function"),
    "union": ("union", "record", *_CALLS, "object"),
    "anonymous_member": ("record", "union"),
    "forward_declaration": ("type", "template", *_CALLS),
    "concept": ("template",),
    "hidden_friend": ("operator", "function"),
    "using_declaration": _NAMED,
    # A mangled name holds its namespaces.
    "inline_namespace": _NAMED,
    "deprecation": (),
    "attribute": (),
    # The caller's own code creates, resumes and destroys a header coroutine:
    # it holds the promise's layout and calls what the promise offers.
    "coroutine": ("inline", "record", "method"),
    # What a header or an include brings is any name a client writes.
    "header_file": (*_NAMED, "constant"),
}

_CLASS_ALTERS: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(
        ("struct/record_opaque", "struct/record_defined", "struct/record_removed"),
        _NAMED,
    ),
    "struct/record_added": ("type",),
    "struct/pointee_rename": _NAMED,
    "struct/record_kind_change": _NAMED,
    # Facts of the member's name; the layout and the call stay.
    "struct/member_rename": ("record",),
    "struct/member_cv_change": ("record",),
    "struct/member_access_change": ("record",),
    # What decides the passing of a class by value, and no member.
    "struct/record_triviality_change": ("record", "special", *_CALLS),
    # A vptr is a member; a virtual destructor destroys.
    **dict.fromkeys(
        (
            "class_virtual/became_polymorphic",
            "class_virtual/lost_polymorphism",
        ),
        ("virtual", *_SIZE),
    ),
    **dict.fromkeys(
        ("class_virtual/virtual_dtor_added", "class_virtual/virtual_dtor_removed"),
        ("virtual", "special"),
    ),
    **dict.fromkeys(
        ("class_virtual/vfunc_became_pure", "class_virtual/pure_vfunc_added"),
        ("virtual", "special"),
    ),
    **dict.fromkeys(
        (
            "class_virtual/method_became_virtual",
            "class_virtual/method_became_nonvirtual",
        ),
        ("virtual", "method"),
    ),
    "class_virtual/polymorphic_class_added": ("type",),
    # A constructor that is not public is a member function to the survey.
    "method/nonpublic_method_added": ("method", "virtual", "special"),
    **{
        f"{enum}/{name}": forms
        for enum in ("enum", "enum_fixed_underlying", "enum_class")
        for name, forms in {
            "range_exceeds_underlying": ("constant", *_SIZE),
            "underlying_type_change": ("constant", *_SIZE),
            "scoped_change": ("constant", *_NAMED),
            "enum_added": ("type", "constant"),
            "enum_removed": ("constant", *_NAMED),
            "became_opaque": ("constant", "type"),
        }.items()
        if name in {c.name for c in EDIT_MODEL[enum]}
    },
    "variable/became_inline": ("object", "constant"),
    "typedef/typedef_added": ("type",),
    "special_member/ctor_removed": ("special", "virtual"),
    **dict.fromkeys(
        (
            "special_member/copy_deleted",
            "special_member/copy_enabled",
            "special_member/move_added",
            "special_member/move_removed",
            "special_member/copy_made_nontrivial",
            "special_member/dtor_added",
            "special_member/dtor_removed",
        ),
        # Whether a class is trivial for calls decides how it is passed.
        ("special", *_CALLS),
    ),
    "special_member/dtor_access_narrowed": ("special", "virtual"),
    "special_member/dtor_exception_spec_change": ("special", "virtual"),
    # A conversion makes an argument for any call.
    **dict.fromkeys(
        (
            "special_member/conversion_added",
            "special_member/conversion_removed",
            "special_member/conversion_retyped",
            "special_member/conversion_explicit_added",
            "special_member/explicit_added",
            "special_member/explicit_removed",
            "special_member/explicit_condition_changed",
        ),
        ("special", "function", "method", "operator"),
    ),
    "class/final_added": ("virtual",),
    "class/final_removed": ("virtual",),
    "class/member_initializer_added": ("record", "special"),
    "class/member_initializer_changed": ("record", "special"),
    "class/member_initializer_removed": ("record", "special"),
    "class/nested_type_added": ("type",),
    "class/nested_type_removed": _NAMED,
    # Granting access to a friend changes no client expression, taking it away
    # does so only inside the friend.
    "class/friend_class_added": ("function", "operator"),
    "class/friend_class_removed": ("function", "operator"),
    "class/became_abstract": ("special", "virtual"),
    "class/base_member_hidden": ("method", "record"),
    "inline_function/constexpr_added": ("inline", "constant"),
    "inline_function/constexpr_removed": ("inline", "constant"),
    "inline_function/consteval_added": ("inline", "constant"),
    "inline_function/consteval_removed": ("inline", "constant"),
    # An object ends argument-dependent lookup: no overload is found beside it.
    "inline_function/became_function_object": ("inline", "function"),
    # The body calls an export of the same library.
    "inline_function/inline_calls_new_export": ("inline", "function"),
    "header_constant/macro_hides_declaration": (*_NAMED, "constant"),
    "callback/callback_typedef_added": ("type",),
    "callback/callback_typedef_removed": ("type", "callback", "function"),
    **dict.fromkeys(
        (
            "callback/ops_slot_appended",
            "callback/ops_slot_inserted",
            "callback/ops_slot_removed",
            "callback/ops_slot_signature_changed",
            "callback/ops_reserved_slot_used",
        ),
        ("callback", "record"),
    ),
    "union/union_added": ("type",),
    "union/union_removed": _NAMED,
    "union/union_opaque": _NAMED,
    "union/union_member_renamed": ("union",),
    "forward_declaration/forward_added": ("type",),
    "template/alias_template_added": ("template", "type"),
    "template/alias_template_changed": ("template", *_NAMED),
    "template/alias_template_removed": ("template", "type"),
    "template/argument_renamed": ("template", *_NAMED),
    # A function template and a function of its name are one overload set.
    **dict.fromkeys(
        (
            "template/template_added",
            "template/template_removed",
            "template/function_template_overloaded",
            "template/function_template_signature_changed",
        ),
        # And it may be a member function's, or a constructor's.
        ("template", "function", "inline", "method", "special"),
    ),
    # A parameter of a class template, whose members it types, or of a function's.
    **dict.fromkeys(
        (
            "template/default_argument_change",
            "template/param_added_defaulted",
            "template/param_added_mandatory",
            "template/param_removed",
            "template/param_retyped",
        ),
        ("template", "record", "function", "inline"),
    ),
    # A symbol's visibility is a free function's or a member function's.
    "function/visibility_change": ("function", "inline", "method"),
    "template/class_template_layout_changed": ("template", "record"),
    "template/class_template_member_removed": ("template", "method"),
    "template/member_template_added": ("template", "method", "special"),
    "template/member_template_removed": ("template", "method", "special"),
    "using_declaration/inheriting_ctor_removed": ("special",),
    "using_declaration/using_added": ("type", "function", "method"),
    "using_declaration/using_directive_added": ("type", "function", "method"),
    "using_declaration/using_enum_added": ("constant",),
    "using_declaration/using_enum_removed": ("constant",),
    "using_declaration/namespace_alias_added": ("type",),
    "using_declaration/namespace_alias_removed": ("type",),
    "inline_namespace/old_version_kept": ("type", "function"),
    # A tag is part of the name of every function written with the tagged one.
    "attribute/abi_tag_change": _NAMED,
    # A member of an instance is a member function.
    "concept/member_constraint_added": ("template", "method"),
    "concept/member_constraint_removed": ("template", "method"),
}

#: Edits that only add a declaration, no expression of an old client reads one,
#: and what it can be found for: the name of a ``type``, a ``function``, a
#: ``value`` or a ``member`` that went, or a ``call`` that no longer matches. A
#: function of another name serves no old call unless the old name is gone: one of
#: the same name is ``overload_added``, which is no plain addition. Member
#: templates, operators and friends have no such class, and a function-like macro
#: rewrites the call.
ADDITIONS: dict[str, frozenset[str]] = {
    name: frozenset(kinds.split())
    for kinds, names in {
        "type": """struct/record_added class_virtual/polymorphic_class_added
            enum/enum_added enum_fixed_underlying/enum_added enum_class/enum_added
            typedef/typedef_added template/alias_template_added
            class/nested_type_added callback/callback_typedef_added
            union/union_added forward_declaration/forward_added
            using_declaration/namespace_alias_added concept/concept_added""",
        "type function": """using_declaration/using_added template/template_added
            using_declaration/using_directive_added""",
        "type function value": "header_file/include_added",
        "function": """function/function_added template/instantiation_added
            method/method_added inline_function/inline_added""",
        "function call": """template/member_template_added
            operator_function/operator_added operator_function/member_operator_added
            operator_function/literal_operator_added
            hidden_friend/friend_function_added""",
        "value": """variable/variable_added static_member/static_member_added
            enum/enumerator_alias_added enum_fixed_underlying/enumerator_alias_added
            enum_class/enumerator_alias_added enum/enumerator_appended
            enum_fixed_underlying/enumerator_appended enum_class/enumerator_appended
            using_declaration/using_enum_added""",
        "type function value member": "header_constant/macro_added",
        "type function call value member": "header_constant/function_macro_added",
        # A friend's access, and a file no old client includes: neither declares
        # anything an old expression can find.
        "": "class/friend_class_added header_file/header_added",
    }.items()
    for name in names.split()
}

#: Per construct, the edits after which an old name or call is not found as it
#: was, by the kind of name.
_WITHDRAWN: dict[str, dict[str, str]] = {
    "struct": {
        "type": "record_removed record_opaque record_kind_change pointee_rename",
        "member": """remove_head_shifts remove_middle_shifts remove_middle_absorbed
            remove_tail_shifts remove_tail_absorbed member_rename
            member_access_change record_opaque""",
    },
    "inheritance": {"call": "base_remove", "member": "base_remove base_access_changed"},
    "function": {
        "call": """param_added param_removed param_retyped param_pointer_level
            param_pointee_cv params_reordered default_argument_changed
            function_removed function_renamed overload_added variadic_change""",
    },
    "class_virtual": {"call": "vfunc_removed vfunc_signature_changed override_removed"},
    **{
        construct: {
            "type": f"enum_removed {opaque}",
            "value": f"""enumerator_removed enumerator_renamed enum_removed
                scoped_change {opaque}""",
        }
        for construct, opaque in (
            # Only an enum with a fixed underlying type has an opaque declaration.
            ("enum", ""),
            ("enum_fixed_underlying", "became_opaque"),
            ("enum_class", "became_opaque"),
        )
    },
    "variable": {"value": "variable_removed variable_renamed"},
    "typedef": {"type": "typedef_removed typedef_renamed"},
    "template": {
        "type": """template_removed alias_template_removed argument_renamed
            param_added_mandatory param_removed param_retyped""",
        "call": """template_removed member_template_removed instantiation_dropped
            function_template_signature_changed function_template_overloaded
            class_template_member_removed""",
    },
    "method": {
        "call": """method_removed method_renamed overload_added overload_removed
            param_added param_added_defaulted param_removed param_retyped
            param_reference_change param_pointee_cv default_argument_removed
            const_added const_removed ref_qualifier_change static_removed
            access_narrowed nonpublic_method_added became_template lost_template
            deleted""",
    },
    "special_member": {
        "call": """ctor_overload_added ctor_first_added ctor_removed ctor_param_added
            ctor_param_added_defaulted ctor_param_retyped ctor_access_narrowed
            explicit_added initializer_list_ctor_added default_ctor_lost copy_deleted
            move_removed assignment_removed conversion_removed conversion_retyped
            conversion_explicit_added""",
    },
    "operator_function": {
        "call": """operator_removed member_operator_removed member_became_free
            free_became_member comparison_from_spaceship literal_operator_removed""",
    },
    "class": {
        "type": "nested_type_removed",
        "member": "field_access_narrowed base_member_hidden",
        "call": "base_member_hidden",
    },
    "static_member": {
        "value": "static_member_removed static_member_access_narrowed",
    },
    "inline_function": {
        "call": """inline_removed inline_signature_changed consteval_added
            became_function_object""",
    },
    "header_constant": {
        "value": "macro_removed macro_form_changed macro_became_constant",
        "call": """function_macro_removed function_macro_params_changed
            macro_became_function macro_hides_declaration""",
    },
    "callback": {"type": "callback_typedef_removed", "member": "ops_slot_removed"},
    "union": {
        "type": "union_removed union_opaque",
        "member": """union_member_removed_absorbed union_member_removed_shrinks
            union_member_renamed union_opaque""",
    },
    "anonymous_member": {"member": "anonymous_member_removed anonymous_became_named"},
    "forward_declaration": {"type": "forward_removed tag_renamed"},
    "concept": {
        "type": "concept_removed constraint_added",
        "call": "member_constraint_added",
    },
    "hidden_friend": {"call": "friend_function_removed friend_became_namespace_scope"},
    "using_declaration": {
        "type": """using_removed using_directive_removed namespace_alias_removed
            namespace_alias_retargeted entity_moved_with_using""",
        "call": "using_removed using_directive_removed inheriting_ctor_removed",
        "value": "using_enum_removed",
    },
    "inline_namespace": {
        "type": """inline_namespace_bumped inline_namespace_added
            inline_namespace_removed namespace_lost_inline""",
        "call": """inline_namespace_bumped inline_namespace_added
            inline_namespace_removed namespace_lost_inline""",
    },
    "attribute": {"call": "abi_tag_change"},
    "header_file": {
        kind: "header_removed include_removed declaration_became_conditional"
        for kind in ("type", "call", "value")
    },
}


#: Of the calls above, those whose function no old name finds any more.
_FUNCTION_GONE = frozenset(
    """function/function_removed function/function_renamed class_virtual/vfunc_removed
    template/template_removed template/member_template_removed
    template/class_template_member_removed method/method_removed
    method/method_renamed method/access_narrowed method/deleted
    operator_function/operator_removed operator_function/member_operator_removed
    inline_function/inline_removed header_constant/function_macro_removed
    hidden_friend/friend_function_removed using_declaration/using_removed
    using_declaration/using_directive_removed inheritance/base_remove
    special_member/ctor_removed special_member/conversion_removed
    operator_function/literal_operator_removed header_file/header_removed
    header_file/include_removed header_file/declaration_became_conditional
    header_constant/macro_hides_declaration""".split()
)


@cache
def withdraws(cls: str) -> frozenset[str]:
    """The kinds of name an edit of class *cls* takes from an old client, or
    leaves for something else to be found under."""
    construct, name = cls.split("/")
    kinds = _WITHDRAWN.get(construct, {})
    found = {kind for kind, names in kinds.items() if name in names.split()}
    return frozenset(found | ({"function"} if cls in _FUNCTION_GONE else set()))


Pair = tuple[str, str]


@cache
def alters(cls: str) -> frozenset[str]:
    """The use forms an edit of class *cls* can change."""
    if cls in INERT:
        return frozenset()
    construct = cls.split("/")[0]
    return frozenset(_CLASS_ALTERS.get(cls, _CONSTRUCT_ALTERS[construct]))


def interact(a: str, b: str) -> bool:
    """Whether one client expression can depend on an edit of each class."""
    if a in ADDITIONS or b in ADDITIONS:
        new, other = (a, b) if a in ADDITIONS else (b, a)
        return other not in ADDITIONS and bool(ADDITIONS[new] & withdraws(other))
    return bool(alters(a) & alters(b))


@cache
def interacting_pairs() -> tuple[Pair, ...]:
    """Every unordered pair of classes that can interact, a class with itself
    included: two edits of one class in one release."""
    classes = [c.id for c in all_model_classes()]
    return tuple(
        (a, b) for a, b in combinations_with_replacement(classes, 2) if interact(a, b)
    )


__all__ = [
    "ADDITIONS",
    "EDIT_MODEL",
    "INERT",
    "USES",
    "alters",
    "interact",
    "interacting_pairs",
    "withdraws",
]
