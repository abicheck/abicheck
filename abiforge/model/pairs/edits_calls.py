"""Edits of functions, member functions, constructors, operators and vtables."""

from __future__ import annotations

from abiforge.model.pairs.base import BASE
from abiforge.model.pairs.changes import (
    Change,
    Edit,
    add_function,
    all_of,
    default_added,
    default_changed,
    default_dropped,
    drop_function,
    insert_function,
    param_added,
    param_dropped,
    params_swapped,
    pop,
    put,
    replace_entry,
    reslot,
    set_function,
    set_param,
)
from abiforge.model.pairs.release import (
    Function,
    Gone,
    Param,
    Release,
)


def _calls(construct: str, ident: str, text: str, tag: str) -> list[Edit]:
    """The edits a function and a member function share, on one overload set."""
    is_method = construct == "method"
    name = BASE.function(ident).name
    scope = BASE.function(ident).scope

    def e(cls: str, change: Change, suffix: str = "") -> Edit:
        return Edit(f"{tag}_{cls}{suffix}", (f"{construct}/{cls}",), change)

    default = "default_argument" if is_method else "default_argument_changed"
    shorter = Function(
        name,
        [Param(p.name, p.type, "", p.weight) for p in BASE.function(ident).params[:-1]],
        value=BASE.function(ident).value + 1,
        scope=scope,
        id=f"{tag}_shorter",
    )
    catches = Function(
        name,
        [Param("s", "const void *")],
        value=207,
        scope=scope,
        const=is_method,
        id=f"{tag}_catches",
    )
    inline = "became_inline"
    return [
        e("param_retyped", set_param(ident, "b", type="double")),
        e("param_retyped", set_param(ident, "p", type="const void *"), "_pointer"),
        e("param_pointee_cv", set_param(ident, "p", type="const int *")),
        e("param_removed", param_dropped(ident, "k")),
        e("param_added", param_added(ident)),
        e("param_renamed", set_param(ident, "a", name="renamed", type="PcNum")),
        Edit(
            f"{tag}_default_added",
            (f"{construct}/{default}{'_added' if is_method else ''}",),
            default_added(ident),
        ),
        Edit(
            f"{tag}_default_removed",
            (f"{construct}/{default}{'_removed' if is_method else ''}",),
            default_dropped(ident),
        ),
        Edit(
            f"{tag}_default_changed",
            (f"{construct}/default_argument_changed",),
            default_changed(ident),
        ),
        e("return_retyped", set_function(ident, ret="double")),
        e("overload_added", add_function(catches), "_catching_text"),
        e("overload_added", add_function(shorter), "_with_fewer_parameters"),
        e(inline, set_function(ident, where="inline")),
        *(
            [
                e("overload_removed", drop_function(text)),
                e("method_removed", drop_function("hold")),
            ]
            if is_method
            else [
                e("params_reordered", params_swapped(ident)),
                Edit(
                    f"{tag}_overload_dropped",
                    ("function/function_removed",),
                    drop_function(text),
                ),
            ]
        ),
    ]


_V = "PcShape"


def _virtual(name: str, value: int, pure: bool = False) -> Function:
    return Function(
        name,
        [Param("v", "int", "", 1)],
        value,
        scope=_V,
        virtual=True,
        pure=pure,
    )


def _not_virtual(ident: str) -> Change:
    def change(r: Release) -> None:
        f = r.function(ident)
        if f.pure:
            raise Gone(f"a definition of {ident}")
        f.virtual = False

    return change


CALLS: tuple[Edit, ...] = (  # -- functions --
    *_calls("function", "pc_call", "pc_call_text", "call"),
    Edit(
        "function_added",
        ("function/function_added",),
        add_function(Function("pc_fresh", [Param("v", "int")], 1)),
    ),
    Edit(
        "function_added_again",
        ("function/function_added",),
        add_function(Function("pc_fresh_two", [Param("r", "PcRec")], 1)),
    ),
    Edit(
        "function_renamed",
        ("function/function_renamed",),
        set_function("pc_name", name="pc_title", id="pc_name"),
    ),
    Edit("function_removed", ("function/function_removed",), drop_function("pc_name")),
    Edit(
        "function_exception_spec",
        ("function/exception_spec_change",),
        set_function("pc_call", noexcept=True),
    ),
    Edit(
        "function_out_of_line",
        ("function/became_out_of_line",),
        set_function("pc_twice", where="library", value=0),
    ),
    # -- member functions --
    *_calls("method", "get", "get_text", "get"),
    Edit(
        "method_added",
        ("method/method_added",),
        add_function(Function("fresh", [Param("v", "int")], 1, scope="PcObj")),
    ),
    Edit(
        "method_added_again",
        ("method/method_added",),
        add_function(Function("fresh_two", [Param("v", "int")], 1, scope="PcObj")),
    ),
    Edit(
        "method_renamed",
        ("method/method_renamed",),
        set_function("quiet", name="silent", id="quiet"),
    ),
    Edit(
        "private_method_added",
        ("method/nonpublic_method_added",),
        add_function(
            Function(
                "get",
                [Param("s", "char *")],
                1,
                scope="PcObj",
                access="private",
                id="get_private",
            )
        ),
    ),
    Edit(
        "private_method_removed",
        ("method/nonpublic_method_removed",),
        drop_function("hidden"),
    ),
    Edit(
        "method_defaulted_param",
        ("method/param_added_defaulted",),
        lambda r: r.function("get").params.append(Param("d", "int", "0")),
    ),
    Edit(
        "method_param_to_reference",
        ("method/param_reference_change",),
        set_param("get", "b", type="const int &"),
    ),
    Edit("method_const", ("method/const_added",), set_function("get", const=True)),
    Edit(
        "method_lost_const",
        ("method/const_removed",),
        set_function("get_text", const=False),
    ),
    Edit(
        "method_ref_qualified",
        ("method/ref_qualifier_change",),
        all_of(set_function("get", ref="&"), set_function("get_text", ref="&")),
    ),
    Edit(
        "method_static",
        ("method/static_added",),
        set_function("get", static=True, value=901),
    ),
    Edit(
        "method_lost_static",
        ("method/static_removed",),
        set_function("make", static=False),
    ),
    Edit(
        "method_private",
        ("method/access_narrowed",),
        set_function("get", access="private"),
    ),
    Edit(
        "method_public",
        ("method/access_widened",),
        set_function("hidden", access="public"),
    ),
    Edit(
        "method_noexcept",
        ("method/noexcept_added",),
        set_function("get", noexcept=True),
    ),
    Edit(
        "method_lost_noexcept",
        ("method/noexcept_removed",),
        set_function("quiet", noexcept=False),
    ),
    Edit(
        "method_out_of_line",
        ("method/became_out_of_line",),
        set_function("near", where="library"),
    ),
    Edit(
        "method_deleted", ("method/deleted",), set_function("get_text", where="deleted")
    ),
    # -- constructors, destructors and operators --
    Edit(
        "ctor_added",
        ("special_member/ctor_overload_added",),
        add_function(
            Function(
                "PcObj",
                [Param("a", "int"), Param("b", "int")],
                430,
                scope="PcObj",
                id="ctor_two",
            )
        ),
    ),
    Edit("ctor_removed", ("special_member/ctor_removed",), drop_function("ctor_text")),
    Edit(
        "ctor_param_added",
        ("special_member/ctor_param_added",),
        lambda r: r.function("ctor_rec").params.append(Param("w", "int")),
    ),
    Edit(
        "ctor_param_defaulted",
        ("special_member/ctor_param_added_defaulted",),
        lambda r: r.function("ctor_rec").params.append(Param("d", "int", "0")),
    ),
    Edit(
        "ctor_param_retyped",
        ("special_member/ctor_param_retyped",),
        set_param("ctor_rec", "v", type="double"),
    ),
    Edit(
        "ctor_explicit",
        ("special_member/explicit_added",),
        set_function("ctor", explicit=True),
    ),
    Edit(
        "ctor_converting",
        ("special_member/explicit_removed",),
        set_function("ctor_text", explicit=False),
    ),
    Edit(
        "ctor_private",
        ("special_member/ctor_access_narrowed",),
        set_function("ctor_rec", access="private"),
    ),
    Edit(
        "dtor_added",
        ("special_member/dtor_added",),
        add_function(Function("~PcObj", [], scope="PcObj")),
    ),
    Edit(
        "copy_added",
        ("special_member/copy_made_nontrivial",),
        add_function(
            Function(
                "PcObj",
                [Param("o", "const PcObj &", "", 1)],
                0,
                scope="PcObj",
                id="ctor_copy",
            )
        ),
    ),
    Edit(
        "member_operator_added",
        ("operator_function/member_operator_added",),
        add_function(Function("operator*", [Param("v", "int")], 1, scope="PcObj")),
    ),
    Edit(
        "member_operator_removed",
        ("operator_function/member_operator_removed",),
        drop_function("plus"),
    ),
    Edit(
        "operator_added",
        ("operator_function/operator_added",),
        add_function(
            Function("operator/", [Param("o", "const PcObj &"), Param("v", "int")], 1)
        ),
    ),
    Edit(
        "operator_added_catching",
        ("operator_function/operator_added",),
        add_function(
            Function(
                "operator+",
                [Param("o", "const PcObj &"), Param("v", "long")],
                1,
                id="free_plus",
            )
        ),
    ),
    Edit(
        "operator_removed",
        ("operator_function/operator_removed",),
        drop_function("minus"),
    ),
    # -- what else a class holds --
    Edit(
        "friend_function_added",
        ("hidden_friend/friend_function_added",),
        put(
            "members",
            "fresh_friend",
            "friend int pc_fresh_friend(const PcObj &o) { return o.seed; }",
        ),
    ),
    Edit(
        "friend_function_removed",
        ("hidden_friend/friend_function_removed",),
        pop("members", "friend_peek"),
    ),
    Edit(
        "friend_class_added",
        ("class/friend_class_added",),
        put("members", "fresh_class", "friend class PcFreshFriend;"),
    ),
    Edit(
        "friend_class_removed",
        ("class/friend_class_removed",),
        pop("members", "friend_class"),
    ),
    Edit(
        "nested_added",
        ("class/nested_type_added",),
        put("members", "fresh_nested", "struct FreshItem { int item; };"),
    ),
    Edit("nested_removed", ("class/nested_type_removed",), pop("members", "nested")),
    Edit(
        "member_template_added",
        ("template/member_template_added",),
        put(
            "members",
            "fresh_as",
            "template <class T> int fresh_as(T v) { return (int)v; }",
        ),
    ),
    Edit(
        "member_template_removed",
        ("template/member_template_removed",),
        pop("members", "as"),
    ),
    Edit(
        "static_added",
        ("static_member/static_member_added",),
        put(
            "statics",
            "fresh_total",
            ("static int fresh_total;", "int PcObj::fresh_total = 1;"),
        ),
    ),
    Edit(
        "static_removed",
        ("static_member/static_member_removed",),
        pop("statics", "old_total"),
    ),
    Edit(
        "static_value_changed",
        ("static_member/static_member_value_changed",),
        replace_entry(
            "statics",
            "limit",
            ("static const int limit = 5;", "const int PcObj::limit;"),
        ),
    ),
    Edit(
        "static_constexpr",
        ("static_member/static_member_became_constexpr",),
        replace_entry(
            "statics",
            "limit",
            ("static constexpr int limit = 4;", "constexpr int PcObj::limit;"),
        ),
    ),
    Edit(
        "static_const",
        ("static_member/static_member_cv_change",),
        replace_entry(
            "statics",
            "total",
            ("static const int total;", "const int PcObj::total = 740;"),
        ),
    ),
    # -- virtual functions --
    Edit(
        "virtual_appended",
        ("class_virtual/vfunc_appended",),
        add_function(_virtual("fresh_end", 1)),
    ),
    Edit(
        "virtual_inserted",
        ("class_virtual/vfunc_inserted",),
        insert_function("rim", _virtual("fresh_slot", 1)),
    ),
    Edit("virtual_removed", ("class_virtual/vfunc_removed",), drop_function("rim")),
    Edit("virtual_swapped", ("class_virtual/vfunc_reordered",), reslot("edge", "top")),
    Edit(
        "virtual_retyped",
        ("class_virtual/vfunc_signature_changed",),
        set_param("area", "v", type="double"),
    ),
    Edit(
        "virtual_pure",
        ("class_virtual/vfunc_became_pure",),
        set_function("top", pure=True),
    ),
    Edit(
        "pure_virtual_added",
        ("class_virtual/pure_vfunc_added",),
        add_function(_virtual("fresh_pure", 1, pure=True)),
    ),
    Edit(
        "method_virtual",
        ("class_virtual/method_became_virtual",),
        set_function("flat", virtual=True),
    ),
    Edit(
        "method_nonvirtual",
        ("class_virtual/method_became_nonvirtual",),
        _not_virtual("top"),
    ),
    Edit(
        "override_added",
        ("class_virtual/override_added",),
        add_function(
            Function(
                "area",
                [Param("r", "PcRec", "", 1), Param("v", "int", "", 1)],
                600,
                scope="PcRound",
                virtual=True,
                override=True,
                id="round_area",
            )
        ),
    ),
    Edit(
        "override_removed",
        ("class_virtual/override_removed",),
        drop_function("round_edge"),
    ),
    Edit("class_final", ("class/final_added",), lambda r: r.final.add("PcRound")),
    Edit(
        "virtual_noexcept",
        ("class_virtual/vfunc_exception_spec_change",),
        set_function("rim", noexcept=True),
    ),
)
