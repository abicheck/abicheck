"""What a report must say for each edit of ``edits.EDITS``, alone or beside another.

``SHOWS[name]`` lists alternatives ``"KIND KIND... @ entity or entity"``: a finding
of one of the kinds that names the entity, whose name
goes on where it ends in ``*``. It is written from the edit: a member that
goes is a removed member of that name, a parameter that changes the mangled name
is the old function gone (or its parameters changed). One edit may make a more
general finding true as well; such an alternative is listed only when it still
names what the edit changed.

``QUIET`` holds the edits no client can observe and a report may leave out.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from functools import cache

from abiforge.model.finding import Finding

QUIET: dict[str, str] = {
    "friend_class_added": "it grants access to a class of the library",
    "using_added": "a further name of a declared type",
    "namespace_alias_added": "a further name of a declared namespace",
    "inline_constexpr": "every use of the function stays valid",
    "ctor_noexcept": "the client does not ask whether construction can throw",
    "object_value_changed": "the value of a mutable object is not a promise",
}

_GONE = "FUNC_REMOVED FUNC_PARAMS_CHANGED FUNC_REMOVED_ELF_ONLY"
_NEW = "FUNC_ADDED FUNC_ADDED_ELF_ONLY"
_MEMBER_GONE = "TYPE_FIELD_REMOVED UNION_FIELD_REMOVED"
_MEMBER_NEW = "TYPE_FIELD_ADDED TYPE_FIELD_ADDED_COMPATIBLE UNION_FIELD_ADDED"
_RETYPED = "TYPE_FIELD_TYPE_CHANGED UNION_FIELD_TYPE_CHANGED"
#: A member that takes the place of one that goes is one finding of both names.
_REPLACED = "TYPE_FIELD_TYPE_CHANGED FIELD_RENAMED USED_RESERVED_FIELD"
_LAYOUT = "TYPE_FIELD_OFFSET_CHANGED"
_TYPE_GONE = "TYPE_REMOVED"
_TYPE_NEW = "TYPE_ADDED"
_VALUE = "ENUM_MEMBER_VALUE_CHANGED"
_MACRO = "PUBLIC_MACRO_VALUE_CHANGED PUBLIC_MACRO_EXPANSION_CHANGED"
_INLINE_GONE = "INLINE_FUNCTION_REMOVED FUNC_REMOVED"
_NOEXCEPT = "FUNC_NOEXCEPT_ADDED FUNC_VIRTUAL_NOEXCEPT_ADDED"
_TABLE = "TYPE_VTABLE_CHANGED"


def _signature(tag: str, name: str) -> dict[str, tuple[str, ...]]:
    """The edits a function and a member function share."""
    gone = (f"{_GONE} @ {name}",)
    return {
        f"{tag}_param_retyped": gone,
        f"{tag}_param_retyped_pointer": gone,
        f"{tag}_param_pointee_cv": gone,
        f"{tag}_param_removed": gone,
        f"{tag}_param_added": gone,
        f"{tag}_default_added": (f"PARAM_DEFAULT_VALUE_ADDED @ {name}",),
        f"{tag}_default_removed": (f"PARAM_DEFAULT_VALUE_REMOVED @ {name}",),
        f"{tag}_default_changed": (f"PARAM_DEFAULT_VALUE_CHANGED @ {name}",),
        f"{tag}_param_renamed": (f"PARAM_RENAMED @ {name}",),
        f"{tag}_return_retyped": (f"FUNC_RETURN_CHANGED @ {name}",),
        f"{tag}_overload_added_catching_text": (f"{_NEW} OVERLOAD_ADDED @ {name}",),
        f"{tag}_overload_added_with_fewer_parameters": (
            f"{_NEW} OVERLOAD_ADDED @ {name}",
        ),
        f"{tag}_became_inline": (
            f"FUNC_BECAME_INLINE FUNC_VISIBILITY_CHANGED @ {name}",
        ),
    }


def _enum(
    tag: str, enum: str, old: str, prefix: str, mid: str, last: str
) -> dict[str, tuple[str, ...]]:
    at = f"{enum}::"
    return {
        # One that takes the value of another that goes reads as its new name.
        f"{tag}_enumerator_inserted": (
            f"ENUM_MEMBER_ADDED @ {at}{prefix}added",
            f"ENUM_MEMBER_RENAMED @ {prefix}added",
        ),
        f"{tag}_enumerator_appended": (f"ENUM_MEMBER_ADDED @ {at}{prefix}appended",),
        f"{tag}_enumerator_alias_added": (f"ENUM_MEMBER_ADDED @ {at}{prefix}alias",),
        f"{tag}_enumerator_renamed": (
            f"ENUM_MEMBER_RENAMED @ {prefix}center",
            f"ENUM_MEMBER_REMOVED @ {at}{mid}",
            f"ENUM_MEMBER_ADDED @ {at}{prefix}center",
        ),
        f"{tag}_enumerator_values_swapped": (
            f"{_VALUE} @ {at}{mid}",
            f"{_VALUE} @ {at}{last}",
        ),
        f"{tag}_enumerator_value_changed": (f"{_VALUE} @ {at}{last}",),
        f"{tag}_enumerator_removed": (f"ENUM_MEMBER_REMOVED @ {at}{last}",),
        f"{tag}_underlying_type_change": (f"ENUM_UNDERLYING_SIZE_CHANGED @ {enum}",),
        f"{tag}_enum_added": (f"{_TYPE_NEW} @ PcNew_{tag}",),
        f"{tag}_enum_removed": (f"{_TYPE_GONE} @ {old}",),
        f"{tag}_enumerator_appended_again": (
            f"ENUM_MEMBER_ADDED @ {at}{prefix}appended_too",
        ),
        f"{tag}_scoped_change": (f"ENUM_BECAME_SCOPED ENUM_LOST_SCOPED @ {enum}",),
        f"{tag}_became_opaque": (f"TYPE_BECAME_OPAQUE @ {old}",),
    }


SHOWS: dict[str, tuple[str, ...]] = {
    "head_removed": (
        f"{_MEMBER_GONE} @ PcRec.id",
        f"{_REPLACED} @ id -> or PcRec::id ->",
    ),
    "middle_removed": (
        f"{_MEMBER_GONE} @ PcRec.num",
        f"{_REPLACED} @ num -> or PcRec::num ->",
    ),
    "tail_removed": (
        f"{_MEMBER_GONE} @ PcRec.last",
        f"{_REPLACED} @ last -> or PcRec::last ->",
    ),
    "cell_middle_removed": (
        f"{_MEMBER_GONE} @ PcCell.sub",
        f"{_REPLACED} @ sub -> or PcCell::sub ->",
    ),
    "cell_tail_removed": (
        f"{_MEMBER_GONE} @ PcCell.edge",
        f"{_REPLACED} @ edge -> or PcCell::edge ->",
    ),
    "head_inserted": (
        f"{_MEMBER_NEW} @ PcRec.fresh_first",
        f"{_REPLACED} @ fresh_first",
    ),
    "middle_inserted": (
        f"{_MEMBER_NEW} @ PcRec.fresh_middle",
        f"{_REPLACED} @ fresh_middle",
    ),
    "gap_filled": (
        f"{_MEMBER_NEW} @ PcRec.fresh_gap",
        f"{_REPLACED} @ fresh_gap",
    ),
    "tail_inserted": (
        f"{_MEMBER_NEW} @ PcRec.fresh_last",
        f"{_REPLACED} @ fresh_last",
    ),
    "cell_tail_filled": (
        f"{_MEMBER_NEW} @ PcCell.fresh_edge",
        f"{_REPLACED} @ fresh_edge",
    ),
    "members_swapped": (f"{_LAYOUT} @ PcRec.tag", f"{_LAYOUT} @ PcRec.kind"),
    "member_grown": (f"{_RETYPED} @ PcRec.count",),
    "cell_member_grown": (f"{_RETYPED} @ PcCell.size",),
    "member_shrunk": (f"{_RETYPED} @ PcRec.id",),
    "cell_member_shrunk": (f"{_RETYPED} @ PcCell.key",),
    "cell_member_refit": (f"{_RETYPED} @ PcCell.len",),
    "base_member_refit": (f"{_RETYPED} @ PcSide.side",),
    "member_aligned": ("TYPE_ALIGNMENT_CHANGED @ PcRec", f"{_LAYOUT} @ PcRec.tag"),
    "cell_member_aligned": (f"{_LAYOUT} @ PcCell.sub",),
    "array_grown": (f"{_RETYPED} @ PcRec.text",),
    "array_filled_gap": (f"{_RETYPED} @ PcRec.text",),
    "array_shrunk": (f"{_RETYPED} @ PcRec.text",),
    "array_left_gap": (f"{_RETYPED} @ PcRec.text",),
    "became_bitfield": ("FIELD_BITFIELD_CHANGED @ PcRec.count",),
    "lost_bitfield": ("FIELD_BITFIELD_CHANGED @ PcRec.hi",),
    "bits_widened": ("FIELD_BITFIELD_CHANGED @ PcRec.hi",),
    "bits_moved": ("FIELD_BITFIELD_CHANGED @ PcRec.hi",),
    "member_renamed": (
        "FIELD_RENAMED @ mark",
        f"{_MEMBER_GONE} @ PcRec.tag",
        f"{_MEMBER_NEW} @ PcRec.mark",
    ),
    "cell_member_renamed": (
        "FIELD_RENAMED @ cipher",
        f"{_MEMBER_GONE} @ PcCell.code",
        f"{_MEMBER_NEW} @ PcCell.cipher",
    ),
    "member_const": ("FIELD_BECAME_CONST @ PcRec",),
    "member_private": ("FIELD_ACCESS_CHANGED @ PcRec",),
    "cell_packed": ("STRUCT_PACKING_CHANGED @ PcCell",),
    "record_aligned": ("TYPE_ALIGNMENT_CHANGED @ PcRec",),
    "record_nontrivial": ("TRIVIALLY_COPYABLE_LOST VALUE_ABI_TRAIT_CHANGED @ PcRec",),
    "info_opaque": ("TYPE_BECAME_OPAQUE @ PcInfo",),
    # The name may stay, for another type: then the alias or that type says so.
    "spare_removed": (
        f"{_TYPE_GONE} TYPEDEF_ADDED @ PcSpare",
        f"{_TYPE_NEW} @ pcm::PcSpare",
    ),
    "record_added": (f"{_TYPE_NEW} @ PcFresh",),
    "record_added_again": (f"{_TYPE_NEW} @ PcFreshTwo",),
    "member_initialized": ("FIELD_DEFAULT_INITIALIZER_CHANGED @ PcRec",),
    "base_removed": ("TYPE_BASE_CHANGED @ PcRec",),
    "base_added": ("TYPE_BASE_CHANGED @ PcRec",),
    "bases_swapped": ("BASE_CLASS_POSITION_CHANGED @ PcRec",),
    "base_grown": (
        f"{_MEMBER_NEW} @ PcSide.fresh_side",
        f"{_REPLACED} @ fresh_side",
    ),
    "base_private": ("BASE_CLASS_ACCESS_NARROWED @ PcRec",),
    **{
        name: said
        for name, said in _enum(
            "enum", "PcKind", "PcOldKind", "PC_", "PC_B", "PC_C"
        ).items()
        if not name.endswith("became_opaque")
    },
    **_enum(
        "enum_fixed_underlying", "PcLevel", "PcOldLevel", "PC_L_", "PC_MID", "PC_TOP"
    ),
    **_enum("enum_class", "PcMode", "PcOldMode", "", "even", "fast"),
    "typedef_grown": ("TYPEDEF_BASE_CHANGED @ PcNum",),
    "typedef_retargeted": ("TYPEDEF_BASE_CHANGED @ PcNum",),
    "typedef_pointee": ("TYPEDEF_BASE_CHANGED @ PcLink",),
    "typedef_removed": ("TYPEDEF_REMOVED @ PcSame",),
    "typedef_added": ("TYPEDEF_ADDED @ PcFreshNum",),
    "typedef_added_for_record": ("TYPEDEF_ADDED @ PcSpare",),
    "typedef_added_for_union": ("TYPEDEF_ADDED @ PcOldData",),
    "forward_removed": (f"{_TYPE_GONE} @ PcLost",),
    "forward_added": (f"{_TYPE_NEW} @ PcFound",),
    "handle_retargeted": ("TYPEDEF_BASE_CHANGED HANDLE_TYPE_CHANGED @ PcHandle",),
    "union_added_absorbed": (
        f"{_MEMBER_NEW} @ PcData.fresh_half",
        f"{_REPLACED} @ fresh_half",
    ),
    "union_added_grows": (
        f"{_MEMBER_NEW} @ PcData.fresh_wide",
        f"{_REPLACED} @ fresh_wide",
    ),
    "union_removed_absorbed": (
        f"{_MEMBER_GONE} @ PcData.real",
        f"{_REPLACED} @ real -> or PcData::real ->",
    ),
    "union_retyped": (f"{_RETYPED} @ PcData.real",),
    "union_resized": (f"{_RETYPED} @ PcData.real",),
    "union_renamed": (
        "FIELD_RENAMED @ decimal",
        f"{_MEMBER_GONE} @ PcData.real",
        f"{_MEMBER_NEW} @ PcData.decimal",
    ),
    "union_removed": (f"{_TYPE_GONE} TYPEDEF_ADDED @ PcOldData",),
    "union_added": (f"{_TYPE_NEW} @ PcFreshData",),
    "callback_param_added": ("TYPEDEF_BASE_CHANGED @ PcHook",),
    "callback_param_removed": ("TYPEDEF_BASE_CHANGED @ PcHook",),
    "callback_param_retyped": ("TYPEDEF_BASE_CHANGED @ PcHook",),
    "callback_return_changed": ("TYPEDEF_BASE_CHANGED @ PcHook",),
    "callback_typedef_removed": ("TYPEDEF_REMOVED @ PcOldHook",),
    "callback_typedef_added": ("TYPEDEF_ADDED @ PcFreshHook",),
    "slot_appended": (
        f"{_MEMBER_NEW} @ PcTab.fresh_slot",
        f"{_REPLACED} @ fresh_slot",
    ),
    "slot_inserted": (
        f"{_MEMBER_NEW} @ PcTab.fresh_step",
        f"{_REPLACED} @ fresh_step",
    ),
    "slot_reserved_used": (
        "USED_RESERVED_FIELD @ reserved",
        f"{_MEMBER_NEW} @ PcTab.fresh_used",
    ),
    **_signature("call", "pc_call or 7pc_callE* or 7pc_call5*"),
    "call_params_reordered": (f"{_GONE} @ pc_call",),
    "call_overload_dropped": (f"{_GONE} @ pc_callPKc",),
    "function_added": (f"{_NEW} @ pc_fresh",),
    "function_added_again": (f"{_NEW} @ pc_fresh_two",),
    "function_renamed": (f"{_GONE} FUNC_LIKELY_RENAMED @ pc_name",),
    "function_removed": (f"{_GONE} @ pc_name",),
    "function_exception_spec": (f"{_NOEXCEPT} @ pc_call or 7pc_call5*",),
    "function_out_of_line": ("FUNC_LOST_INLINE FUNC_EXPORT_ADDED @ pc_twice",),
    **_signature("get", "PcObj::get or 5PcObj3getE*"),
    "get_overload_removed": (f"{_GONE} @ 3getEPKc",),
    "get_method_removed": (f"{_GONE} @ PcObj::hold",),
    "method_added": (f"{_NEW} @ PcObj::fresh",),
    "method_added_again": (f"{_NEW} @ PcObj::fresh_two",),
    "method_renamed": (f"{_GONE} FUNC_LIKELY_RENAMED @ PcObj::quiet",),
    "private_method_added": (f"{_NEW} OVERLOAD_ADDED @ 3getEPc",),
    "private_method_removed": (f"{_GONE} @ PcObj::hidden",),
    "method_defaulted_param": (f"{_GONE} @ PcObj::get or 5PcObj3getE*",),
    "method_param_to_reference": (f"{_GONE} @ PcObj::get or 5PcObj3getE*",),
    "method_const": (f"{_GONE} FUNC_CV_CHANGED @ PcObj::get or 5PcObj3getE*",),
    "method_lost_const": (f"{_GONE} FUNC_CV_CHANGED @ 3getEPKc",),
    "method_ref_qualified": (
        f"{_GONE} FUNC_REF_QUAL_CHANGED @ PcObj::get or 5PcObj3getE*",
    ),
    "method_static": ("FUNC_STATIC_CHANGED @ PcObj::get or 5PcObj3getE*",),
    "method_lost_static": ("FUNC_STATIC_CHANGED @ PcObj::make",),
    "method_private": ("METHOD_ACCESS_CHANGED @ PcObj::get or 5PcObj3getE*",),
    "method_public": ("METHOD_ACCESS_WIDENED @ PcObj::hidden",),
    "method_noexcept": (f"{_NOEXCEPT} @ PcObj::get or 5PcObj3getE*",),
    "method_lost_noexcept": ("FUNC_NOEXCEPT_REMOVED @ PcObj::quiet",),
    "method_out_of_line": ("FUNC_LOST_INLINE FUNC_EXPORT_ADDED @ PcObj::near",),
    "method_deleted": (
        "FUNC_DELETED DELETED_OVERLOAD_ADDED @ 3getEPKc or PcObj::get(const char",
    ),
    "ctor_added": (f"{_NEW} @ PcObjC2Eii",),
    "ctor_removed": (f"{_GONE} @ PcObjC2EPKc",),
    "ctor_param_added": (f"{_GONE} @ PcObjC2E5PcReci",),
    "ctor_param_defaulted": (f"{_GONE} @ PcObjC2E5PcReci",),
    "ctor_param_retyped": (f"{_GONE} @ PcObjC2E5PcReci",),
    "ctor_explicit": ("CTOR_EXPLICIT_ADDED @ PcObj",),
    "ctor_converting": ("CTOR_EXPLICIT_REMOVED @ PcObj",),
    "ctor_private": ("METHOD_ACCESS_CHANGED @ PcObj",),
    "dtor_added": (f"{_NEW} @ PcObjD2Ev", "FUNC_LOST_INLINE @ ~PcObj"),
    "copy_added": (f"{_NEW} @ PcObjC2ERKS_",),
    "member_operator_added": (f"{_NEW} @ PcObj::operator**",),
    "member_operator_removed": (f"{_GONE} @ PcObj::operator+",),
    "operator_added": (f"{_NEW} @ operator/",),
    "operator_added_catching": (f"{_NEW} @ plRK5PcObj*",),
    "operator_removed": (f"{_GONE} @ operator-",),
    "friend_function_added": (f"{_NEW} HIDDEN_FRIEND_ADDED @ pc_fresh_friend",),
    "friend_function_removed": (f"{_INLINE_GONE} HIDDEN_FRIEND_REMOVED @ pc_peek",),
    "friend_class_removed": ("CLASS_TEMPLATE_FRIEND_REMOVED @ PcObj",),
    "nested_added": (f"{_TYPE_NEW} @ FreshItem",),
    "nested_removed": (f"{_TYPE_GONE} @ Item",),
    "member_template_added": (f"{_NEW} @ fresh_as",),
    "member_template_removed": (f"{_INLINE_GONE} @ PcObj::as",),
    "static_added": ("VAR_ADDED @ PcObj::fresh_total",),
    "static_removed": ("VAR_REMOVED @ PcObj::old_total",),
    "static_value_changed": ("CONSTANT_CHANGED VAR_VALUE_CHANGED @ PcObj::limit",),
    "static_constexpr": (
        "SYMBOL_BINDING_BECAME_UNIQUE SYMBOL_BINDING_CHANGED @ limit",
    ),
    "static_const": ("VAR_BECAME_CONST @ PcObj::total",),
    "virtual_appended": (f"{_NEW} @ PcShape::fresh_end",),
    "virtual_inserted": (f"{_NEW} @ PcShape::fresh_slot",),
    "virtual_removed": (f"{_GONE} FUNC_VIRTUAL_REMOVED @ PcShape::rim",),
    "virtual_swapped": (
        f"{_TABLE} @ PcShape::edge",
        f"{_TABLE} @ PcShape::top",
        # The table itself, with the two in their new order.
        f"{_TABLE} @ 3topEi, _ZN7PcShape4edgeEi",
    ),
    "virtual_retyped": (f"{_GONE} @ 4areaE*",),
    "virtual_pure": ("FUNC_VIRTUAL_BECAME_PURE @ PcShape::top",),
    "pure_virtual_added": (f"{_NEW} FUNC_PURE_VIRTUAL_ADDED @ PcShape::fresh_pure",),
    "method_virtual": ("FUNC_VIRTUAL_ADDED @ PcShape::flat",),
    "method_nonvirtual": ("FUNC_VIRTUAL_REMOVED @ PcShape::top",),
    "override_added": (f"{_NEW} @ PcRound::area",),
    "override_removed": (f"{_GONE} @ PcRound::edge",),
    "class_final": ("TYPE_BECAME_FINAL @ PcRound",),
    "virtual_noexcept": (f"{_NOEXCEPT} @ PcShape::rim",),
    "macro_bound_changed": (f"{_MACRO} @ PC_LEN",),
    "macro_default_changed": (f"{_MACRO} @ PC_STEP",),
    "macro_removed": ("PUBLIC_MACRO_REMOVED @ PC_GONE",),
    "macro_added": ("PUBLIC_MACRO_ADDED @ PC_FRESH",),
    "macro_added_for_function": (f"PUBLIC_MACRO_ADDED {_MACRO} @ pc_name",),
    "macro_added_for_member": (f"PUBLIC_MACRO_ADDED {_MACRO} @ tag",),
    "macro_retyped": (f"{_MACRO} @ PC_FORM",),
    "macro_constant": (f"{_MACRO} PUBLIC_MACRO_REMOVED @ PC_GONE",),
    "macro_body_changed": (f"{_MACRO} @ PC_TWICE",),
    "macro_function_added": ("PUBLIC_MACRO_ADDED @ PC_FRESH_CALL",),
    "macro_function_removed": ("PUBLIC_MACRO_REMOVED @ PC_PLUS",),
    "macro_params_changed": (f"{_MACRO} @ PC_TWICE",),
    "macro_became_function": (f"{_MACRO} PUBLIC_MACRO_REMOVED @ PC_PLUS",),
    "inline_added": (f"{_NEW} @ pc_fresh_inline",),
    "inline_removed": (f"{_INLINE_GONE} @ pc_plain",),
    "inline_body_changed": ("INLINE_BODY_CHANGED @ pc_twice",),
    "inline_lost_constexpr": ("FUNC_CONSTEXPR_REMOVED @ pc_fixed",),
    "object_added": ("VAR_ADDED @ pc_fresh_count",),
    "object_removed": ("VAR_REMOVED @ pc_old_count",),
    "object_grown": ("SYMBOL_SIZE_CHANGED VAR_TYPE_CHANGED @ pc_pair",),
    "object_retyped": ("VAR_TYPE_CHANGED @ pc_rate",),
    "object_const": ("VAR_BECAME_CONST @ pc_count",),
    "template_layout_changed": (
        f"{_MEMBER_NEW} @ .fresh_box",
        f"{_REPLACED} @ fresh_box",
    ),
    "template_member_removed": (f"{_INLINE_GONE} @ first",),
    "template_default_changed": ("DEFAULT_TEMPLATE_ARG_CHANGED @ PcBox*",),
    "template_param_added": (
        "TEMPLATE_PARAMETERS_CHANGED CLASS_TEMPLATE_SPECIALIZATION_CHANGED"
        " TEMPLATE_BODY_CHANGED INLINE_FUNCTION_REMOVED @ PcBox*",
    ),
    "template_added": (f"{_TYPE_NEW} @ PcFreshBox",),
    "template_removed": (f"{_TYPE_GONE} @ PcOldBox",),
    "function_template_removed": (f"{_INLINE_GONE} @ pc_min",),
    "function_template_added": (f"{_NEW} @ pc_fresh_abs",),
    "function_template_overloaded": (f"{_NEW} OVERLOAD_ADDED @ pc_max",),
    "function_template_signature": (
        f"{_INLINE_GONE} HEADER_ONLY_FUNCTION_PARAMS_CHANGED @ pc_max",
    ),
    "partial_removed": ("CLASS_TEMPLATE_SPECIALIZATION_CHANGED @ PcBox<",),
    "partial_added": ("CLASS_TEMPLATE_SPECIALIZATION_CHANGED @ , 7",),
    "alias_changed": ("TYPEDEF_BASE_CHANGED @ PcWide",),
    "alias_added": ("TYPEDEF_ADDED @ PcFreshAlias",),
    "alias_removed": ("TYPEDEF_REMOVED @ PcOldWide",),
    "using_removed": ("USING_DECLARATION_REMOVED @ PcIn",),
    "using_added_for_record": (f"{_TYPE_NEW} @ pcm::PcSpare",),
    "directive_removed": ("USING_DECLARATION_REMOVED @ ::",),
    "namespace_alias_removed": ("NAMESPACE_ALIAS_CHANGED @ pcs",),
    "inline_namespace_bumped": (f"{_GONE} INLINE_NAMESPACE_MOVED @ pc_ver",),
    "inline_namespace_removed": (f"{_GONE} INLINE_NAMESPACE_MOVED @ pc_ver",),
    "inline_namespace_added": (f"{_GONE} INLINE_NAMESPACE_MOVED @ pc_call",),
    "cell_head_inserted": (
        f"{_MEMBER_NEW} @ PcCell.fresh_key",
        f"{_REPLACED} @ fresh_key",
    ),
    "cell_middle_inserted": (
        f"{_MEMBER_NEW} @ PcCell.fresh_len",
        f"{_REPLACED} @ fresh_len",
    ),
    "cell_appended": (
        f"{_MEMBER_NEW} @ PcCell.fresh_long",
        f"{_REPLACED} @ fresh_long",
    ),
    "cell_gap_filled": (
        f"{_MEMBER_NEW} @ PcCell.fresh_byte",
        f"{_REPLACED} @ fresh_byte",
    ),
    "middle_gap_filled": (
        f"{_MEMBER_NEW} @ PcRec.fresh_hole",
        f"{_REPLACED} @ fresh_hole",
    ),
    "middle_removed_again": (
        f"{_MEMBER_GONE} @ PcRec.count",
        f"{_REPLACED} @ count -> or PcRec::count ->",
    ),
    "cell_head_removed": (
        f"{_MEMBER_GONE} @ PcCell.key",
        f"{_REPLACED} @ key -> or PcCell::key ->",
    ),
    "cell_code_removed": (
        f"{_MEMBER_GONE} @ PcCell.code",
        f"{_REPLACED} @ code -> or PcCell::code ->",
    ),
    "spare_union_added": (
        f"{_MEMBER_NEW} @ PcData.fresh_quarter",
        f"{_REPLACED} @ fresh_quarter",
    ),
    "anonymous_added": (f"{_MEMBER_NEW} {_REPLACED} @ fresh_az",),
    "anonymous_removed": (f"{_MEMBER_GONE} @ ay", f"{_REPLACED} @ ay ->"),
    "anonymous_grew": (f"{_MEMBER_NEW} {_REPLACED} @ fresh_aw",),
    "anonymous_named": (
        f"{_MEMBER_NEW} {_REPLACED} @ fresh_name",
        f"{_MEMBER_GONE} @ ax",
    ),
    "initializer_changed": ("FIELD_DEFAULT_INITIALIZER_CHANGED @ PcInfo",),
    "initializer_removed": ("FIELD_DEFAULT_INITIALIZER_REMOVED @ PcInfo",),
    "ctor_first": (
        f"{_NEW} TYPE_LOST_AGGREGATE_INITIALIZATION AGGREGATE_INITIALIZATION_LOST FUNC_LOST_INLINE @ PcCell or PcCellC2Ev",
    ),
    "ctor_first_base": (f"{_NEW} FUNC_LOST_INLINE @ PcBase or PcBaseC2Ev",),
    "ctor_inline": (
        "FUNC_BECAME_INLINE FUNC_VISIBILITY_CHANGED FUNC_REMOVED_ELF_ONLY @ PcObj or PcObjC2Ei",
    ),
    "ctor_added_again": (f"{_NEW} @ PcObjC2Eiii",),
    "dtor_removed": (f"{_GONE} FUNC_BECAME_INLINE @ PcGuardD2Ev or ~PcGuard",),
    "dtor_private": ("METHOD_ACCESS_CHANGED @ PcGuard or ~PcGuard",),
    "dtor_throws": (
        "FUNC_NOEXCEPT_REMOVED FUNC_EXCEPTION_SPEC_CHANGED @ PcGuard or ~PcGuard",
    ),
    "copy_deleted": ("FUNC_DELETED @ PcGuard", f"{_GONE} @ PcGuardC2ERKS_"),
    "move_added": (f"{_NEW} @ PcGuardC2EOS_",),
    "guard_field_public": ("FIELD_ACCESS_WIDENED @ PcGuard",),
    "guard_field_const": ("FIELD_BECAME_CONST @ PcGuard",),
    "conversion_removed": (f"{_GONE} @ PcObjcv6PcMode* or operator PcMode",),
    "conversion_explicit": (
        "CONVERSION_EXPLICIT_ADDED CTOR_EXPLICIT_ADDED FUNC_EXPLICIT_ADDED @ PcObj",
    ),
    "conversion_retyped": (
        f"{_GONE} CONVERSION_OPERATOR_TYPE_CHANGED @ PcObjcv6PcMode* or operator PcMode or PcObj",
    ),
    "conversion_added": (f"{_NEW} @ PcObjcvP6PcCell* or operator PcCell",),
    "hold_template": (f"{_GONE} FUNC_BECAME_TEMPLATE @ hold or 4holdEi",),
    "same_ordinary": (f"{_NEW} {_INLINE_GONE} @ PcObj::same or 4sameE*",),
    "method_lost_constexpr": ("FUNC_CONSTEXPR_REMOVED @ PcObj::fixed",),
    "reference_to_value": ("FUNC_RETURN_CHANGED @ PcObj::at",),
    "quiet_return_retyped": ("FUNC_RETURN_CHANGED @ PcObj::quiet or 5quietEi",),
    "private_method_added_again": (f"{_NEW} @ PcObj::fresh_own",),
    "make_removed": (f"{_GONE} @ PcObj::make",),
    "pure_lost": (
        "FUNC_VIRTUAL_LOST_PURE FUNC_VISIBILITY_CHANGED FUNC_EXPORT_ADDED TYPE_LOST_ABSTRACT @ PcPure or PcPure::must",
    ),
    "typedef_removed_again": ("TYPEDEF_REMOVED @ PcSameToo",),
    "macro_removed_again": ("PUBLIC_MACRO_REMOVED @ PC_FORM",),
    "static_retyped": ("VAR_TYPE_CHANGED @ PcObj::total",),
    "static_left_header": (
        "CONSTANT_REMOVED CONSTANT_CHANGED VAR_VALUE_CHANGED @ limit",
    ),
    "static_private": ("VAR_ACCESS_CHANGED @ PcObj::total",),
    "static_public": ("VAR_ACCESS_WIDENED @ PcObj::own_total",),
    "object_renamed": ("VAR_REMOVED VAR_RENAMED @ pc_old_count",),
    "template_body_changed": ("TEMPLATE_BODY_CHANGED INLINE_BODY_CHANGED @ width",),
    "template_param_retyped": (
        "CLASS_TEMPLATE_SPECIALIZATION_CHANGED TEMPLATE_PARAMETERS_CHANGED TEMPLATE_PARAM_TYPE_CHANGED INLINE_FUNCTION_REMOVED @ PcBox*",
    ),
    "typedef_same_grown": ("TYPEDEF_BASE_CHANGED @ PcSame",),
    "typedef_too_retargeted": ("TYPEDEF_BASE_CHANGED @ PcSameToo",),
    "macro_plus_changed": (f"{_MACRO} @ PC_PLUS",),
    "enum_enumerator_inserted_again": (
        "ENUM_MEMBER_ADDED @ PcKind::PC_added_too",
        "ENUM_MEMBER_RENAMED @ PC_added_too",
    ),
    "info_tail_removed": (f"{_MEMBER_GONE} @ PcInfo.more",),
    "template_layout_grown": (f"{_MEMBER_NEW} @ .fresh_more",),
    "ctor_rec_removed": (f"{_GONE} @ PcObjC2E5PcReci",),
    "name_return_retyped": ("FUNC_RETURN_CHANGED @ pc_name",),
    "name_param_retyped": (f"{_GONE} @ pc_name or 7pc_namei*",),
    "hold_param_retyped": (f"{_GONE} @ PcObj::hold or 4holdEi*",),
    "using_removed_again": ("USING_DECLARATION_REMOVED @ PcOut",),
}


@cache
def _alternatives(name: str) -> tuple[tuple[frozenset[str], re.Pattern[str]], ...]:
    out = []
    for text in SHOWS[name]:
        kinds, _, entity = text.partition(" @ ")
        # A whole name: ``pc_fresh`` is not named by ``pc_fresh_two``.
        names = (
            re.escape(one.removesuffix("*"))
            + ("" if one.endswith("*") or not one[-1].isalnum() else r"(?!\w)")
            for one in entity.split(" or ")
        )
        out.append((frozenset(kinds.split()), re.compile("|".join(names))))
    return tuple(out)


def _said(f: Finding) -> str:
    """Every name the finding gives its subject."""
    member = [f"{n}.{f.field_name}" for n in f.names()] if f.field_name else []
    values = [v for v in (f.field_name, f.old_value, f.new_value, f.text) if v]
    return " | ".join([*f.names(), *member, *values])


def hidden(names: Iterable[str], findings: Iterable[Finding]) -> tuple[str, ...]:
    """The edits of *names* the report does not show."""
    said = [(f.kind, _said(f)) for f in findings]
    return tuple(
        name
        for name in names
        if name not in QUIET
        and not any(
            kind in kinds and entity.search(text)
            for kinds, entity in _alternatives(name)
            for kind, text in said
        )
    )
