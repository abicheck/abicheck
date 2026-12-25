"""A second edit of the classes a release makes twice, and the classes of one
member only: an anonymous union, a default initializer, a class passed by value."""

from __future__ import annotations

from abiforge.model.pairs.changes import (
    Change,
    Edit,
    add_function,
    all_of,
    drop,
    drop_function,
    insert,
    pop,
    put,
    replace_entry,
    set_function,
    set_member,
    set_param,
    set_record,
    set_text,
)
from abiforge.model.pairs.release import (
    Field,
    Function,
    Gone,
    Object,
    Param,
    Release,
)


def _anonymous(old: str, new: str) -> Change:
    def change(r: Release) -> None:
        member = r.record("PcRec").field("")
        if old not in member.type:
            raise Gone(old)
        member.type = member.type.replace(old, new)

    return change


MORE: tuple[Edit, ...] = (  # -- a second edit of a class releases make twice --
    Edit(
        "cell_head_inserted",
        ("struct/insert_head_shifts",),
        insert("PcCell", "key", Field("fresh_key", "long", 0)),
    ),
    Edit(
        "cell_middle_inserted",
        ("struct/insert_middle_shifts",),
        insert("PcCell", "len", Field("fresh_len", "int", 0)),
    ),
    Edit(
        "cell_appended",
        ("struct/insert_tail_shifts",),
        insert("PcCell", None, Field("fresh_long", "double", 0)),
    ),
    Edit(
        "cell_gap_filled",
        ("struct/insert_tail_absorbed",),
        insert("PcCell", None, Field("fresh_byte", "char", 0)),
    ),
    Edit(
        "middle_gap_filled",
        ("struct/insert_middle_absorbed",),
        insert("PcRec", "count", Field("fresh_hole", "char", 0)),
    ),
    Edit(
        "middle_removed_again",
        ("struct/remove_middle_shifts",),
        drop("PcRec", "count"),
    ),
    Edit("cell_head_removed", ("struct/remove_head_shifts",), drop("PcCell", "key")),
    Edit(
        "cell_code_removed", ("struct/remove_middle_absorbed",), drop("PcCell", "code")
    ),
    Edit(
        "spare_union_added",
        ("union/union_member_added_absorbed",),
        insert("PcData", None, Field("fresh_quarter", "char", 0)),
    ),
    Edit(
        "anonymous_added",
        ("anonymous_member/anonymous_member_added",),
        _anonymous("float ay;", "float ay; short fresh_az;"),
    ),
    Edit(
        "anonymous_removed",
        ("anonymous_member/anonymous_member_removed",),
        _anonymous(" float ay;", ""),
    ),
    Edit(
        "anonymous_grew",
        ("anonymous_member/anonymous_union_grew",),
        _anonymous("float ay;", "float ay; long fresh_aw[2];"),
    ),
    Edit(
        "anonymous_named",
        ("anonymous_member/anonymous_became_named",),
        set_member("PcRec", "", name="fresh_name"),
    ),
    Edit(
        "initializer_changed",
        ("class/member_initializer_changed",),
        set_member("PcInfo", "more", init="4"),
    ),
    Edit(
        "initializer_removed",
        ("class/member_initializer_removed",),
        set_member("PcInfo", "more", init=""),
    ),
    Edit(
        "ctor_first",
        ("special_member/ctor_first_added",),
        set_record("PcCell", ctor=True),
    ),
    Edit(
        "ctor_first_base",
        ("special_member/ctor_first_added",),
        set_record("PcBase", ctor=True),
    ),
    Edit(
        "ctor_inline",
        ("special_member/ctor_became_inline",),
        set_function("ctor", where="inline"),
    ),
    Edit(
        "ctor_noexcept",
        ("special_member/ctor_noexcept_change",),
        set_function("ctor", noexcept=True),
    ),
    Edit(
        "ctor_added_again",
        ("special_member/ctor_overload_added",),
        add_function(
            Function(
                "PcObj",
                [Param("a", "int"), Param("b", "int"), Param("c", "int")],
                431,
                scope="PcObj",
                id="ctor_three",
            )
        ),
    ),
    Edit("dtor_removed", ("special_member/dtor_removed",), drop_function("~PcGuard")),
    Edit(
        "dtor_private",
        ("special_member/dtor_access_narrowed",),
        set_function("~PcGuard", access="private"),
    ),
    Edit(
        "dtor_throws",
        ("special_member/dtor_exception_spec_change",),
        set_function("~PcGuard", throws=True),
    ),
    Edit(
        "copy_deleted",
        ("special_member/copy_deleted",),
        set_function("guard_copy", where="deleted"),
    ),
    Edit(
        "move_added",
        ("special_member/move_added",),
        add_function(
            Function(
                "PcGuard", [Param("o", "PcGuard &&")], scope="PcGuard", id="guard_move"
            )
        ),
    ),
    Edit(
        "guard_field_public",
        ("class/field_access_widened",),
        set_member("PcGuard", "secret", access="public"),
    ),
    Edit(
        "guard_field_const",
        ("class/field_cv_change",),
        set_member("PcGuard", "guard", const=True),
    ),
    Edit(
        "conversion_removed",
        ("special_member/conversion_removed",),
        drop_function("to_mode"),
    ),
    Edit(
        "conversion_explicit",
        ("special_member/conversion_explicit_added",),
        set_function("to_mode", explicit=True),
    ),
    Edit(
        "conversion_retyped",
        ("special_member/conversion_retyped",),
        set_function("to_mode", name="operator PcLevel", ret="PcLevel", id="to_mode"),
    ),
    Edit(
        "conversion_added",
        ("special_member/conversion_added",),
        add_function(
            Function(
                "operator PcCell *",
                [],
                0,
                "PcCell *",
                scope="PcObj",
                const=True,
                id="to_cell",
            )
        ),
    ),
    Edit(
        "hold_template",
        ("method/became_template",),
        all_of(
            set_function("hold", template=True, where="inline"),
            set_param("hold", "v", type="T"),
        ),
    ),
    Edit(
        "same_ordinary",
        ("method/lost_template",),
        all_of(
            set_function("same", template=False, where="library"),
            set_param("same", "v", type="int"),
        ),
    ),
    Edit(
        "method_lost_constexpr",
        ("method/constexpr_change",),
        set_function("fixed", constexpr=False),
    ),
    Edit(
        "reference_to_value",
        ("method/return_cv_ref_change",),
        set_function("at", ret="int"),
    ),
    Edit(
        "quiet_return_retyped",
        ("method/return_retyped",),
        set_function("quiet", ret="double"),
    ),
    Edit(
        "private_method_added_again",
        ("method/nonpublic_method_added",),
        add_function(
            Function(
                "fresh_own", [Param("v", "int")], 1, scope="PcObj", access="private"
            )
        ),
    ),
    Edit("make_removed", ("method/method_removed",), drop_function("make")),
    Edit(
        "pure_lost",
        ("class_virtual/vfunc_lost_pure",),
        set_function("must", pure=False),
    ),
    Edit(
        "typedef_removed_again",
        ("typedef/typedef_removed",),
        pop("typedefs", "PcSameToo"),
    ),
    Edit(
        "macro_removed_again",
        ("header_constant/macro_removed",),
        pop("macros", "PC_FORM"),
    ),
    Edit(
        "static_retyped",
        ("static_member/static_member_retyped",),
        replace_entry(
            "statics", "total", ("static float total;", "float PcObj::total = 740;")
        ),
    ),
    Edit(
        "static_left_header",
        ("static_member/static_member_lost_constexpr",),
        replace_entry(
            "statics",
            "limit",
            ("static const int limit;", "const int PcObj::limit = 4;"),
        ),
    ),
    Edit(
        "static_private",
        ("static_member/static_member_access_narrowed",),
        replace_entry(
            "statics",
            "total",
            ("private: static int total; public:", "int PcObj::total = 740;"),
        ),
    ),
    Edit(
        "static_public",
        ("static_member/static_member_access_widened",),
        replace_entry(
            "statics",
            "own_total",
            ("static int own_total;", "int PcObj::own_total = 760;"),
        ),
    ),
    Edit(
        "object_renamed",
        ("variable/variable_renamed",),
        all_of(
            pop("objects", "pc_old_count"),
            put("objects", "pc_new_count", Object("pc_new_count", "int @", "720")),
        ),
    ),
    Edit(
        "template_body_changed",
        ("template/definition_changed",),
        set_text("early:box", "return N;", "return N + 1;"),
    ),
    Edit(
        "template_param_retyped",
        ("template/param_retyped",),
        set_text("early:box", "int N = 2", "long N = 2"),
    ),
    Edit(
        "using_removed_again",
        ("using_declaration/using_removed",),
        pop("texts", "using_far"),
    ),
    Edit(
        "typedef_same_grown",
        ("typedef/retarget_size_change",),
        replace_entry("typedefs", "PcSame", "typedef long PcSame;"),
    ),
    Edit(
        "typedef_too_retargeted",
        ("typedef/retarget_same_size",),
        replace_entry("typedefs", "PcSameToo", "typedef unsigned PcSameToo;"),
    ),
    Edit(
        "macro_plus_changed",
        ("header_constant/function_macro_body_changed",),
        replace_entry("macros", "PC_PLUS", ("x", "((x) + 2)")),
    ),
    Edit(
        "enum_enumerator_inserted_again",
        ("enum/enumerator_inserted",),
        lambda r: r.enum("PcKind").items.insert(2, ("PC_added_too", None)),
    ),
    Edit(
        "info_tail_removed",
        ("struct/remove_tail_shifts",),
        drop("PcInfo", "more"),
    ),
    Edit(
        "template_layout_grown",
        ("template/class_template_layout_changed",),
        set_text("early:box", "T v; int width", "T v; int fresh_more; int width"),
    ),
    Edit(
        "ctor_rec_removed", ("special_member/ctor_removed",), drop_function("ctor_rec")
    ),
    Edit(
        "name_return_retyped",
        ("function/return_retyped",),
        set_function("pc_name", ret="double"),
    ),
    Edit(
        "name_param_retyped",
        ("function/param_retyped",),
        set_param("pc_name", "v", type="double"),
    ),
    Edit(
        "hold_param_retyped",
        ("method/param_retyped",),
        set_param("hold", "v", type="double"),
    ),
)
