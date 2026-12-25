"""Edits of macros, constants, header functions, objects, templates and namespaces."""

from __future__ import annotations

from abiforge.model.pairs.changes import (
    Edit,
    add_function,
    all_of,
    drop_function,
    pop,
    put,
    replace_entry,
    set_function,
    set_text,
    without,
)
from abiforge.model.pairs.release import (
    Function,
    Object,
    Param,
)

NAMES: tuple[Edit, ...] = (  # -- macros, constants, inline functions and objects --
    Edit(
        "macro_bound_changed",
        ("header_constant/macro_value_changed",),
        replace_entry("macros", "PC_LEN", (None, "10")),
    ),
    Edit(
        "macro_default_changed",
        ("header_constant/macro_value_changed",),
        replace_entry("macros", "PC_STEP", (None, "4")),
    ),
    Edit("macro_removed", ("header_constant/macro_removed",), pop("macros", "PC_GONE")),
    Edit(
        "macro_added",
        ("header_constant/macro_added",),
        put("macros", "PC_FRESH", (None, "8")),
    ),
    Edit(
        "macro_added_for_function",
        ("header_constant/macro_added",),
        put("late", "pc_name", "pc_title"),
        "function_renamed",
    ),
    Edit(
        "macro_added_for_member",
        ("header_constant/macro_added",),
        put("late", "tag", "mark"),
        "member_renamed",
    ),
    Edit(
        "macro_retyped",
        ("header_constant/macro_type_changed",),
        replace_entry("macros", "PC_FORM", (None, "7u")),
    ),
    Edit(
        "macro_constant",
        ("header_constant/macro_became_constant",),
        all_of(
            pop("macros", "PC_GONE"),
            put("texts", "early:gone", "enum { PC_GONE = 5 };"),
        ),
    ),
    Edit(
        "macro_body_changed",
        ("header_constant/function_macro_body_changed",),
        replace_entry("macros", "PC_TWICE", ("x", "((x) * 3)")),
    ),
    Edit(
        "macro_function_added",
        ("header_constant/function_macro_added",),
        put("macros", "PC_FRESH_CALL", ("x", "(x)")),
    ),
    Edit(
        "macro_function_removed",
        ("header_constant/function_macro_removed",),
        pop("macros", "PC_PLUS"),
    ),
    Edit(
        "macro_params_changed",
        ("header_constant/function_macro_params_changed",),
        replace_entry("macros", "PC_TWICE", ("x, y", "((x) * (y))")),
    ),
    Edit(
        "macro_became_function",
        ("header_constant/macro_became_function",),
        all_of(
            pop("macros", "PC_PLUS"),
            put("texts", "plus", "inline int PC_PLUS(int x) { return x + 1; }"),
        ),
    ),
    Edit(
        "inline_added",
        ("inline_function/inline_added",),
        add_function(
            Function("pc_fresh_inline", [Param("v", "int")], 1, where="inline")
        ),
    ),
    Edit(
        "inline_removed",
        ("inline_function/inline_removed",),
        drop_function("pc_plain"),
    ),
    Edit(
        "inline_body_changed",
        ("inline_function/inline_body_changed",),
        set_function("pc_twice", value=2),
    ),
    Edit(
        "inline_constexpr",
        ("inline_function/constexpr_added",),
        set_function("pc_plain", constexpr=True),
    ),
    Edit(
        "inline_lost_constexpr",
        ("inline_function/constexpr_removed",),
        set_function("pc_fixed", constexpr=False),
    ),
    Edit(
        "object_added",
        ("variable/variable_added",),
        put("objects", "pc_fresh_count", Object("pc_fresh_count", "int @", "1")),
    ),
    Edit(
        "object_removed",
        ("variable/variable_removed",),
        pop("objects", "pc_old_count"),
    ),
    Edit(
        "object_value_changed",
        ("variable/initial_value_change",),
        lambda r: setattr(r.objects["pc_count"], "value", "701"),
    ),
    Edit(
        "object_grown",
        ("variable/size_grows",),
        replace_entry(
            "objects",
            "pc_pair",
            Object("pc_pair", "int @[3]", "{ 730, 731, 732 }", const=True),
        ),
    ),
    Edit(
        "object_retyped",
        ("variable/retyped_same_size",),
        lambda r: setattr(r.objects["pc_rate"], "type", "float @"),
    ),
    Edit(
        "object_const",
        ("variable/cv_change",),
        lambda r: setattr(r.objects["pc_count"], "const", True),
    ),
    # -- templates --
    Edit(
        "template_layout_changed",
        ("template/class_template_layout_changed",),
        set_text("early:box", "{ T v;", "{ int fresh_box; T v;"),
    ),
    Edit(
        "template_member_removed",
        ("template/class_template_member_removed",),
        set_text("early:box", " int first() const { return (int)v; }", ""),
    ),
    Edit(
        "template_default_changed",
        ("template/default_argument_change",),
        set_text("early:box", "int N = 2", "int N = 4"),
    ),
    Edit(
        "template_param_added",
        ("template/param_added_defaulted",),
        set_text("early:box", "int N = 2>", "int N = 2, class U = T>"),
    ),
    Edit(
        "template_added",
        ("template/template_added",),
        put(
            "texts", "early:fresh_box", "template <class T> struct PcFreshBox { T v; };"
        ),
    ),
    Edit("template_removed", ("template/template_removed",), pop("texts", "early:old")),
    Edit(
        "function_template_removed",
        ("template/template_removed",),
        pop("texts", "min"),
    ),
    Edit(
        "function_template_added",
        ("template/template_added",),
        put(
            "texts", "fresh_abs", "template <class T> T pc_fresh_abs(T a) { return a; }"
        ),
    ),
    Edit(
        "function_template_overloaded",
        ("template/function_template_overloaded",),
        put(
            "texts",
            "max3",
            "template <class T> T pc_max(T a, T b, T c) { return pc_max(pc_max(a, b), c); }",
        ),
    ),
    Edit(
        "function_template_signature",
        ("template/function_template_signature_changed",),
        # The overload of three is that function already.
        all_of(
            without("texts", "max3"),
            set_text("max", "(T a, T b)", "(T a, T b, T c)"),
        ),
    ),
    Edit(
        "partial_removed",
        ("template/partial_specialization_removed",),
        pop("texts", "early:partial"),
    ),
    Edit(
        "partial_added",
        ("template/partial_specialization_added",),
        put(
            "texts",
            "early:partial_fresh",
            "template <class T> struct PcBox<T, 7> { int width() const { return 7; } };",
        ),
    ),
    Edit(
        "alias_changed",
        ("template/alias_template_changed",),
        set_text("alias", "PcBox<T, 3>", "PcBox<T, 5>"),
    ),
    Edit(
        "alias_added",
        ("template/alias_template_added",),
        put(
            "texts",
            "fresh_alias",
            "template <class T> using PcFreshAlias = PcBox<T, 6>;",
        ),
    ),
    Edit(
        "alias_removed",
        ("template/alias_template_removed",),
        pop("texts", "old_alias"),
    ),
    # -- namespaces and using-declarations --
    Edit("using_removed", ("using_declaration/using_removed",), pop("texts", "using")),
    Edit(
        "using_added",
        ("using_declaration/using_added",),
        put("texts", "fresh_using", "using pcn::PcTwo;"),
    ),
    Edit(
        "using_added_for_record",
        ("using_declaration/using_added",),
        put(
            "texts",
            "spare_using",
            "namespace pcm { struct PcSpare { int spare; }; } using pcm::PcSpare;",
        ),
        "spare_removed",
    ),
    Edit(
        "directive_removed",
        ("using_declaration/using_directive_removed",),
        set_text("directive", " using namespace pcd;", ""),
    ),
    Edit(
        "namespace_alias_removed",
        ("using_declaration/namespace_alias_removed",),
        pop("texts", "ns_alias"),
    ),
    Edit(
        "namespace_alias_added",
        ("using_declaration/namespace_alias_added",),
        put("texts", "fresh_ns_alias", "namespace pcq = pcn;"),
    ),
    Edit(
        "inline_namespace_bumped",
        ("inline_namespace/inline_namespace_bumped",),
        all_of(
            set_function("pc_ver", scope="pc_v2"),
            lambda r: r.inline_namespaces.add("pc_v2"),
        ),
    ),
    Edit(
        "inline_namespace_removed",
        ("inline_namespace/inline_namespace_removed",),
        set_function("pc_ver", scope=""),
    ),
    Edit(
        "inline_namespace_added",
        ("inline_namespace/inline_namespace_added",),
        all_of(
            set_function("pc_call", scope="pc_v3"),
            set_function("pc_call_text", scope="pc_v3"),
            lambda r: r.inline_namespaces.add("pc_v3"),
        ),
    ),
)
