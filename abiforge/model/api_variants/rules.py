"""Which factor each edit class has, and the rule that excludes a value.

``domain`` states, for a class, the values of every factor. ``problem`` names
the language or ABI rule by which a combination of values does not exist. A
value that no rule excludes must be generated: nothing is left out silently.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache

from abiforge.model.api_variants import types as t_
from abiforge.model.api_variants.callables import (
    CTOR_EDITS,
    FRIEND_EDITS,
    FUNCTION_EDITS,
    INLINE_EDITS,
    METHOD_EDITS,
    OPERATOR_EDITS,
    default_of,
)
from abiforge.model.api_variants.core import Instance
from abiforge.model.api_variants.macros import MACRO_EDITS, literals
from abiforge.model.api_variants.objects import (
    CALLBACK_EDITS,
    STATIC_MEMBER_EDITS,
    TYPEDEF_EDITS,
    VARIABLE_EDITS,
)
from abiforge.model.api_variants.records import STRUCT_EDITS, UNION_EDITS
from abiforge.model.api_variants.shapes import (
    CONTEXTS,
    POSITIONS,
    REACHES,
    SPELLINGS,
    at_position,
    position_problem,
    spelling_problem,
)
from abiforge.model.api_variants.types import STDS, TYPES, lang

#: The edits a schema writes for every operand type, by construct.
TYPED: dict[str, tuple[str, ...]] = {
    "inheritance": (
        "base_add_nonvirtual",
        "base_add_virtual",
        "base_remove",
        "base_reorder",
        "base_became_virtual",
        "base_became_nonvirtual",
        "base_layout_changed",
    ),
    "class_virtual": (
        "vfunc_appended",
        "vfunc_inserted",
        "vfunc_removed",
        "vfunc_reordered",
        "vfunc_signature_changed",
        "pure_vfunc_added",
    ),
    "template": ("instantiation_added", "instantiation_dropped"),
    "struct": STRUCT_EDITS,
    "union": UNION_EDITS,
    "function": FUNCTION_EDITS,
    "method": METHOD_EDITS,
    "special_member": (
        *CTOR_EDITS,
        "ctor_access_narrowed",
        "ctor_defaulted",
        "ctor_noexcept_change",
        "initializer_list_ctor_added",
        "conversion_added",
        "conversion_removed",
        "conversion_retyped",
        "conversion_explicit_added",
    ),
    "variable": VARIABLE_EDITS,
    "static_member": STATIC_MEMBER_EDITS,
    "typedef": TYPEDEF_EDITS,
    "callback": CALLBACK_EDITS,
    "inline_function": INLINE_EDITS,
    "operator_function": OPERATOR_EDITS,
    "hidden_friend": FRIEND_EDITS,
    "header_constant": MACRO_EDITS,
}
#: Classes that name an operand type and have no schema yet. Their instances
#: are part of the denominator and count as open.
UNWRITTEN: dict[str, tuple[str, ...]] = {
    "function": ("calling_convention_change",),
    "method": (
        "return_cv_ref_change",
        "became_template",
        "lost_template",
        "constexpr_change",
    ),
    "operator_function": (
        "member_became_free",
        "free_became_member",
        "comparison_from_spaceship",
    ),
    "class": (
        "field_access_narrowed",
        "field_access_widened",
        "field_mutable_change",
        "field_cv_change",
        "member_initializer_added",
        "member_initializer_changed",
        "member_initializer_removed",
        "standard_layout_lost",
    ),
    "static_member": (
        "static_member_value_changed",
        "static_member_became_constexpr",
        "static_member_lost_constexpr",
        "static_member_access_widened",
    ),
    "variable": (
        "initial_value_change",
        "tls_change",
        "alignment_change",
        "became_inline",
    ),
    "callback": (
        "callback_variadic_change",
        "callback_convention_change",
        "ops_slot_appended",
        "ops_slot_inserted",
        "ops_slot_removed",
        "ops_slot_signature_changed",
        "ops_reserved_slot_used",
    ),
    "anonymous_member": (
        "anonymous_member_added",
        "anonymous_member_removed",
        "fields_grouped_in_anonymous",
        "anonymous_became_named",
        "anonymous_union_grew",
    ),
    "enum": ("underlying_type_change",),
    "enum_fixed_underlying": ("underlying_type_change",),
    "enum_class": ("underlying_type_change",),
    "inline_function": (
        "constexpr_added",
        "constexpr_removed",
    ),
    "header_constant": (
        "macro_type_changed",
        "macro_became_constant",
    ),
    "template": (
        "param_retyped",
        "specialization_added",
        "specialization_removed",
        "partial_specialization_added",
        "partial_specialization_removed",
        "class_template_layout_changed",
        "alias_template_changed",
        "variable_template_changed",
        "function_template_signature_changed",
        "default_argument_change",
    ),
}
NO_OPERAND = (
    "the edit names no type: what it changes (a name, a scope, a specifier, an "
    "enumerator, a set of declarations) is the same whatever the types around it"
)

_POINTER_LEVEL = (
    "param_pointee_cv",
    "param_pointer_level",
    "return_pointee_cv",
    "return_pointer_level",
    "callback_param_pointee_cv",
    "retarget_pointee",
)
_BY_FACTOR = ("param_reference_change",)
_RETYPES = {
    "retype_grows": t_.GROWS,
    "retype_shrinks": t_.SHRINKS,
    "retype_same_layout": t_.SAME_SIZE,
    "union_member_retyped_same_size": t_.SAME_SIZE,
    "union_member_resized": t_.GROWS,
    "retyped_same_size": t_.SAME_SIZE,
    "size_grows": t_.GROWS,
    "size_shrinks": t_.SHRINKS,
    "retarget_size_change": {**t_.SHRINKS, **t_.GROWS},
    "retarget_same_size": t_.SAME_SIZE,
    "retarget_pointee": t_.RETYPE,
    "param_retyped": t_.RETYPE,
    "return_retyped": t_.RETYPE,
    "ctor_param_retyped": t_.RETYPE,
    "vfunc_signature_changed": t_.RETYPE,
    "conversion_retyped": t_.RETYPE,
    "static_member_retyped": t_.RETYPE,
    "callback_param_retyped": t_.RETYPE,
    "callback_return_changed": t_.RETYPE,
    "inline_signature_changed": t_.RETYPE,
}
_MEMBERS = {"method", "special_member", "static_member"}
_CXX_CONSTRUCTS = {
    "class",
    "enum_class",
    "template",
    "inheritance",
    "class_virtual",
    *_MEMBERS,
    "operator_function",
    "hidden_friend",
}
_CXX_EDITS = {
    "constexpr_added",
    "constexpr_removed",
    "overload_added",
    "default_argument_changed",
    "exception_spec_change",
    "language_linkage_change",
    "respelled",
    "callback_noexcept_change",
}


def is_typed(cls: str) -> bool:
    construct, edit = cls.split("/")
    return edit in TYPED.get(construct, ())


def has_operand(cls: str) -> bool:
    construct, edit = cls.split("/")
    return is_typed(cls) or edit in UNWRITTEN.get(construct, ())


def new_type(cls: str, name: str) -> str:
    """What the class makes of the operand type *name*; ``-`` when it keeps it."""
    table = _RETYPES.get(cls.split("/")[1])
    return table.get(name, "") if table else "-"


@cache
def domain(cls: str) -> dict[str, tuple[str, ...]]:
    """The values of each factor of the typed class *cls*, the plainest first."""
    construct, edit = cls.split("/")
    stds = ("c++17", *(s for s in STDS if s != "c++17"))
    if construct == "header_constant" and is_typed(cls):
        # [cpp.replace]: the preprocessor knows no scope and no declaration.
        return {
            "type": tuple(TYPES),
            "std": stds,
            "spelling": ("direct",),
            "position": ("-",),
            "context": ("global",),
        }
    if construct in ("struct", "union"):
        positions: tuple[str, ...] = REACHES
    elif edit in _POINTER_LEVEL or edit in _BY_FACTOR:
        positions = ("-",)
    else:
        positions = POSITIONS
    return {
        "type": tuple(TYPES),
        "std": stds,
        "spelling": SPELLINGS,
        "position": positions,
        "context": CONTEXTS,
    }


def problem(inst: Instance) -> str:
    """The rule by which *inst* does not exist, or ``""``."""
    return next(filter(None, (rule(inst) for _, rule in RULES)), "")


def _type_problem(inst: Instance) -> str:
    t = TYPES[inst.type]
    if not t.exists(inst.std):
        return f"{inst.std} has no such type"
    if inst.new_type == "":
        return "the type has no counterpart of the size the class asks for"
    if inst.new_type != "-" and not t_.ALL_TYPES[inst.new_type].exists(inst.std):
        return f"{inst.std} does not have the type the edit moves to"
    return ""


def _context_problem(inst: Instance) -> str:
    c, context = inst.construct, inst.context
    if c == "template" and context == "extern_c":
        return "[temp.pre]: a template cannot have C linkage"
    if (
        c == "template"
        and inst.edit == "variable_template_changed"
        and inst.std == "c++11"
    ):
        return "N3651: variable templates require C++14"
    if (
        c == "variable"
        and inst.edit == "became_inline"
        and (inst.is_c or inst.std in ("c++11", "c++14"))
    ):
        return "P0386R2: inline variables require C++17"
    if inst.is_c:
        if c == "enum_fixed_underlying" and inst.std != "c23":
            return "N3030: fixed underlying types require C23"
        if c in _CXX_CONSTRUCTS or inst.edit in _CXX_EDITS:
            return "C has no such declaration"
        return "" if context == "global" else "C has one scope for declarations"
    if context in ("class", "class_template") and (
        c in ("function", "variable", "inline_function")
        or inst.edit in ("operator_added", "operator_removed")
    ):
        return "in a class this is a member, a construct of its own"
    if context == "extern_c":
        if c in _MEMBERS or inst.edit.startswith("member_operator_"):
            return "[dcl.link]/5: C linkage is ignored for class members"
        if c == "operator_function":
            return "gcc names a C operator `_Zls`, clang gives it its C++ name"
        if inst.edit in ("overload_added", "overload_removed"):
            return "[dcl.link]/6: two C functions of one name are one function"
        if inst.edit == "language_linkage_change":
            return "the declaration has C linkage already"
    return ""


def _place_problem(inst: Instance) -> str:
    c, place, t = inst.construct, inst.position, TYPES[inst.type]
    is_ref = t.category == "reference"
    if c in ("struct", "union"):
        if inst.is_c and place in ("base", "template_argument"):
            return "C has neither base classes nor templates"
        if c == "union" and place == "base":
            return "[class.union]/4: a union is no base class"
        if t.name == "rref" and place in ("parameter", "result"):
            return "[class.copy.ctor]/10: an rvalue reference member deletes the copy"
        if inst.edit.endswith("_opaque") and place not in (
            "object",
            "parameter",
            "result",
        ):
            return "the header itself needs the definition there"
        if inst.edit in ("record_kind_change",) and place == "base":
            return "[class.union]/4: a union is no base class"
        return ""
    if place == "-":
        return ""
    if inst.edit == "param_added_defaulted" and place == "template_argument":
        if is_ref or t.name == "nontrivial":
            return "[dcl.init.aggr]/5: the member has no empty initializer"
    return position_problem(t, place, inst.std)


def _spelling_problem(inst: Instance) -> str:
    c, spelling = inst.construct, inst.spelling
    if spelling == "trailing_result" and c not in ("function", "method"):
        return "only a function declaration has a result type to trail"
    if c == "typedef" and spelling not in ("typedef", "using"):
        return "the edit is of the typedef itself: it is spelled one of two ways"
    if spelling == "macro":
        return ""
    return spelling_problem(TYPES[inst.type], spelling, inst.std)


def _macro_problem(inst: Instance) -> str:
    if inst.spelling != "macro":
        return ""
    # A record is reached at a place of its own; the operand in it is plain.
    place = "-" if inst.construct in ("struct", "union") else inst.position
    return next(
        filter(
            None,
            (
                spelling_problem(
                    at_position(t_.ALL_TYPES[name], place),
                    "macro",
                    inst.std,
                )
                for name in (inst.type, inst.new_type)
                if name != "-"
            ),
        ),
        "",
    )


def _edit_problem(inst: Instance) -> str:
    c, edit, t = inst.construct, inst.edit, TYPES[inst.type]
    is_ref = t.category == "reference" or inst.position == "referent"
    is_array = t.category == "array" and inst.position in ("-", "plain", *REACHES)
    if edit.startswith("conversion_") and inst.position == "plain" and is_array:
        return "[class.conv.fct]: a conversion function cannot return an array"
    if inst.is_c and edit == "member_access_change":
        return "[class.access]: C has no private member access specifier"
    if inst.is_c and edit == "record_triviality_change":
        return "[class.dtor]: C has no user-provided destructor"
    if c == "union" or edit == "record_kind_change":
        if t.category == "reference":
            return "[class.union]/2: a union has no member of reference type"
        if t.category == "non-trivial class":
            return "[class.union]/4: the member deletes the union's special members"
    if edit == "packing_change" and is_ref:
        return "gcc keeps a reference aligned in a packed class and clang does not"
    if edit.startswith("array_") and is_ref:
        return "[dcl.array]/4: there are no arrays of references"
    if edit in (
        "member_cv_change",
        "param_qualifier_change",
        "cv_change",
        "static_member_cv_change",
    ):
        if is_ref:
            return "[dcl.ref]/1: a reference has no const of its own"
        if is_array and edit == "param_qualifier_change":
            return "[dcl.fct]/5: the parameter is a pointer, its const the pointee's"
    if edit == "macro_value_changed" and not literals(t.name):
        return "[lex.literal]: the type has no literal, a macro would name an object"
    if edit in _POINTER_LEVEL and t.category == "reference":
        return "[dcl.ref]/5: there are no pointers to references"
    if edit == "param_reference_change" and t.category == "reference":
        return "the parameter is a reference already"
    if edit in ("return_retyped", "callback_return_changed") and is_array:
        return "[dcl.fct]/11: a function returns no array"
    if edit == "param_added_defaulted" and inst.position == "plain":
        if not default_of(t):
            return "[dcl.init.ref]/5: a default for T & needs an object of its own"
    if edit == "params_reordered" and inst.position == "plain":
        # wchar_t is a typedef of int in C.
        if inst.type == "int" or (inst.is_c and inst.type == "wchar"):
            return "both parameters have the same type"
    if edit == "callback_noexcept_change" and inst.std in ("c++11", "c++14"):
        return "[except.spec]: noexcept is part of a type since C++17"
    if edit.startswith("union_member_added_") or edit.startswith(
        "union_member_removed_"
    ):
        fits = max(t.size, t.align) <= 4
        if fits != edit.endswith("_absorbed"):
            return "the member's size puts the edit into the sibling class"
    return ""


#: Each rule with the factors it reads, so that a search can give up on a
#: partly chosen row.
RULES: tuple[tuple[tuple[str, ...], Callable[[Instance], str]], ...] = (
    (("type", "std"), _type_problem),
    (("context", "std"), _context_problem),
    (("type", "position", "std"), _place_problem),
    (("type", "spelling", "std"), _spelling_problem),
    (("type", "position", "spelling", "std"), _macro_problem),
    (("type", "position", "std"), _edit_problem),
)

__all__ = [
    "NO_OPERAND",
    "RULES",
    "TYPED",
    "UNWRITTEN",
    "domain",
    "has_operand",
    "is_typed",
    "lang",
    "new_type",
    "problem",
]
