"""Common template edits: heads, defaults, arguments and uninstantiated patterns.

``_HEADS`` crosses what an edit does to a template's parameter list with the
kind of template that carries the list. A library exports nothing for an
uninstantiated template, so the header is the only evidence and every break
here is a source break.
"""

from __future__ import annotations

from abiforge.model.common_edits import Form, Step

#: kind -> (declaration with ``{H}`` for the head, client using ``{A}`` as the
#: arguments, whether the use can deduce the first argument).
_KINDS: dict[str, tuple[str, str]] = {
    "function": (
        "{H} int $(int v) {{ return v + 1; }}",
        "r = $<{A}>(2);",
    ),
    "member_function": (
        "struct $_c {{ {H} int as(int v) const {{ return v + 1; }} int k; }};",
        "$_c c; r = c.as<{A}>(2);",
    ),
    "class": (
        "{H} struct $ {{ int v; }};",
        "$<{A}> s; s.v = 2; r = s.v;",
    ),
    "alias": (
        "{H} using $ = int;",
        "$<{A}> v = 2; r = v;",
    ),
    "member_of_class": (
        "struct $_c {{ {H} struct In {{ int v; }}; int k; }};",
        "$_c::In<{A}> s; s.v = 2; r = s.v;",
    ),
}

#: edit -> (old head, old arguments, new head, outcome, why)
_HEADS: dict[str, tuple[str, str, str, str, str]] = {
    "parameter_added": (
        "template <class T>",
        "int",
        "template <class T, class U>",
        "source",
        "a use that names the old argument list has one argument too few",
    ),
    "kind_changed": (
        "template <class T>",
        "int",
        "template <int N>",
        "source",
        "a type is no longer an argument",
    ),
    "value_parameter_narrowed": (
        "template <unsigned N>",
        "300",
        "template <signed char N>",
        "source",
        "the old argument is a narrowing conversion ([temp.arg.nontype])",
    ),
    "pack_removed": (
        "template <class... T>",
        "int, long",
        "template <class T>",
        "source",
        "a use with two arguments has one too many",
    ),
    "defaulted_parameter_added": (
        "template <class T>",
        "int",
        "template <class T, class U = int>",
        "none",
        "uses with the old argument list still name a specialization",
    ),
    "parameter_renamed": (
        "template <class T>",
        "int",
        "template <class Element>",
        "none",
        "a template parameter's name is part of no contract",
    ),
}
_SIBLINGS = {
    "parameter_added": "defaulted_parameter_added",
    "kind_changed": "parameter_renamed",
    "value_parameter_narrowed": "parameter_renamed",
    "pack_removed": "parameter_renamed",
    "defaulted_parameter_added": "parameter_added",
    "parameter_renamed": "kind_changed",
}
_CLASSES = {
    "parameter_added": "param_added_mandatory",
    "kind_changed": "param_retyped",
    "value_parameter_narrowed": "param_retyped",
    "pack_removed": "param_removed",
    "defaulted_parameter_added": "param_added_defaulted",
    "parameter_renamed": "definition_changed",
}


def _head_steps() -> list[Step]:
    out = []
    for kind, (decl, client) in _KINDS.items():
        for edit, (old, args, new, breaks, why) in _HEADS.items():
            tag = f"cxx_head_{kind}"
            carried = "pack" if "..." in old else "value" if "N>" in old else "type"
            out.append(
                Step(
                    f"{tag}_{edit}",
                    "template_head",
                    Form(decl.format(H=old), "", client.format(A=args)),
                    Form(decl.format(H=new)),
                    breaks,
                    why,
                    kinds=(
                        "TEMPLATE_PARAM_LIST_CHANGED MANDATORY_TEMPLATE_PARAM_ADDED"
                        if edit == "parameter_added"
                        else "TEMPLATE_PARAM_LIST_CHANGED",
                    )
                    if breaks != "none"
                    else (),
                    sibling=f"{tag}_{_SIBLINGS[edit]}",
                    verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK")
                    if edit == "defaulted_parameter_added"
                    else None,
                    constructs=("template",),
                    edit_classes=(f"template/{_CLASSES[edit]}",),
                    fixture=f"{tag}_{carried}",
                    point={"template": kind, "edit": edit},
                )
            )
    return out


#: how -> (old default, new default, declarations both use, outcome, why)
_DEFAULTS: dict[str, tuple[str, str, str, str]] = {
    "value_product": ("int N = 8", "int N = 4 * 2", "none", "the same value"),
    "value_named": ("int N = 8", "int N = $_K", "none", "the constant is 8"),
    "type_alias": ("class T = int", "class T = $_I", "none", "the alias names int"),
    "value_changed": (
        "int N = 8",
        "int N = 16",
        "binary",
        "an empty argument list now names another specialization with another layout",
    ),
    "type_changed": (
        "class T = int",
        "class T = double",
        "binary",
        "an empty argument list now names another specialization with another layout",
    ),
}


def _default_steps() -> list[Step]:
    out = []
    for how, (old, new, breaks, why) in _DEFAULTS.items():
        value = old.startswith("int")
        member = "int v[N];" if value else "T v[2];"

        def form(head: str) -> Form:
            return Form(
                "constexpr int $_K = 8;\nusing $_I = int;\n"
                f"template <{head}> struct $ {{ {member} }};\n"
                'extern "C" void $_fill($<> *p);\nextern "C" unsigned long $_size();',
                'extern "C" void $_fill($<> *p) { p->v[1] = 3; }\n'
                'extern "C" unsigned long $_size() { return sizeof($<>); }',
                "$<> s; $_fill(&s); r = (int)s.v[1] * 2 + ($_size() == sizeof(s));",
            )

        fixture = f"cxx_default_{'value' if value else 'type'}"
        out.append(
            Step(
                f"cxx_default_argument_{how}",
                "default_template_argument",
                form(old),
                form(new),
                breaks,
                why,
                kinds=(
                    "TEMPLATE_PARAM_DEFAULT_CHANGED DEFAULT_TEMPLATE_ARG_CHANGED "
                    "FUNC_PARAMS_CHANGED",
                )
                if breaks != "none"
                else (),
                sibling="cxx_default_argument_"
                + (
                    f"{'value' if value else 'type'}_changed"
                    if breaks == "none"
                    else ("value_product" if value else "type_alias")
                ),
                constructs=("template",),
                edit_classes=("template/default_argument_change",),
                fixture=fixture,
                point={"default": how},
            )
        )
    traits = (
        "template <class T> struct $_int { static constexpr bool value = false; };\n"
        "template <> struct $_int<int> { static constexpr bool value = true; };\n"
        "template <class T> struct $_num { static constexpr bool value = true; };\n"
        "template <bool B, class T = void> struct $_if {};\n"
        "template <class T> struct $_if<true, T> { typedef T type; };\n"
    )

    def constrained(trait: str) -> Form:
        return Form(
            f"{traits}template <class T, class = typename $_if<$_{trait}<T>::value>::type> "
            "T $(T v) { return v; }",
            "",
            "r = (int)$(1.5);",
        )

    out += [
        Step(
            "cxx_enable_if_tightened",
            "sfinae_constraint",
            constrained("num"),
            constrained("int"),
            "source",
            "an argument the old condition accepted is rejected",
            kinds=("TEMPLATE_PARAM_DEFAULT_CHANGED TEMPLATE_PARAM_LIST_CHANGED",),
            sibling="cxx_enable_if_parameter_renamed",
            constructs=("template",),
            edit_classes=("template/default_argument_change",),
            fixture="cxx_enable_if",
        ),
        Step(
            "cxx_enable_if_parameter_renamed",
            "sfinae_constraint",
            constrained("num"),
            Form(
                constrained("num").header.replace(
                    "template <class T, class = typename $_if<$_num<T>::value>::type> "
                    "T $(T v)",
                    "template <class V, class = typename $_if<$_num<V>::value>::type> "
                    "V $(V v)",
                )
            ),
            "none",
            "the condition is the same for every argument",
            sibling="cxx_enable_if_tightened",
            constructs=("template",),
            edit_classes=("template/definition_changed",),
            fixture="cxx_enable_if",
        ),
    ]
    return out


#: member edit -> (old, new, client statements, outcome, kinds, why)
_PATTERNS: dict[str, tuple[str, str, str, str, str, str]] = {
    "method_added": (
        "T v;",
        "T v; int more() const { return 1; }",
        "$<int> s; s.v = 2; r = s.v;",
        "none",
        "",
        "an old use names only old members",
    ),
    "static_member_removed": (
        "T v; static int cap() { return 4; }",
        "T v;",
        "r = $<int>::cap();",
        "source",
        "INLINE_FUNCTION_REMOVED FUNC_REMOVED TEMPLATE_BODY_CHANGED",
        "the member is gone from every specialization",
    ),
    "constant_changed": (
        "T v; static constexpr int k = 4;",
        "T v; static constexpr int k = 8;",
        "r = $<int>::k;",
        "source",
        "CONSTANT_CHANGED VAR_VALUE_CHANGED CONSTEXPR_VALUE_CHANGED "
        "TEMPLATE_BODY_CHANGED",
        "a rebuilt client gets another value",
    ),
    "enumerator_changed": (
        "T v; enum { k = 4 };",
        "T v; enum { k = 8 };",
        "r = $<int>::k;",
        "source",
        "ENUM_MEMBER_VALUE_CHANGED ENUM_LAST_MEMBER_VALUE_CHANGED CONSTANT_CHANGED "
        "TEMPLATE_BODY_CHANGED",
        "a rebuilt client gets another value",
    ),
    "static_became_member": (
        "T v; static int cap() { return 4; }",
        "T v; int cap() { return 4; }",
        "r = $<int>::cap();",
        "source",
        "FUNC_STATIC_CHANGED INLINE_FUNCTION_REMOVED",
        "the call needs an object now",
    ),
    "constexpr_dropped": (
        "T v; static constexpr int cap() { return 4; }",
        "T v; static int cap() { return 4; }",
        'static_assert($<int>::cap() == 4, ""); r = 1;',
        "source",
        "FUNC_CONSTEXPR_REMOVED",
        "the call is no longer a constant expression",
    ),
    "became_final": (
        "T v;",
        "",
        "struct $_d : $<int> { }; $_d s; s.v = 2; r = s.v;",
        "source",
        "TYPE_BECAME_FINAL",
        "no class can derive from a specialization any more",
    ),
    "pure_virtual_added": (
        "T v; virtual int f() { return 1; }",
        "T v; virtual int f() { return 1; } virtual int g() = 0;",
        "$<int> s; r = s.f();",
        "source",
        "FUNC_PURE_VIRTUAL_ADDED TYPE_BECAME_ABSTRACT TYPE_VTABLE_CHANGED "
        "FUNC_VIRTUAL_ADDED VIRTUAL_METHOD_ADDED",
        "the specialization is abstract",
    ),
}


def _pattern_steps() -> list[Step]:
    out = []
    for edit, (old, new, client, breaks, kinds, why) in _PATTERNS.items():
        final = " final" if edit == "became_final" else ""
        body = new or old
        silent = {
            "constant_changed": "sources compile: the rebuilt value differs",
            "enumerator_changed": "sources compile: the rebuilt value differs",
        }.get(edit, "")
        verdict = {
            "constant_changed": ("COMPATIBLE_WITH_RISK", "BREAKING"),
            "enumerator_changed": ("COMPATIBLE_WITH_RISK", "BREAKING"),
            "pure_virtual_added": ("API_BREAK", "BREAKING"),
            "method_added": ("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
        }.get(edit)
        out.append(
            Step(
                f"cxx_pattern_{edit}",
                "uninstantiated_template_member",
                Form(f"template <class T> struct $ {{ {old} }};", "", client),
                Form(f"template <class T> struct ${final} {{ {body} }};"),
                breaks,
                why,
                kinds=(kinds,) if kinds else (),
                sibling="cxx_pattern_method_added"
                if breaks != "none"
                else "cxx_pattern_static_member_removed",
                verdict=verdict,
                silent=silent,
                constructs=("template",),
                edit_classes=("template/definition_changed",),
                point={"member": edit},
            )
        )
    for how, new, breaks in (
        ("dropped", "template <class T> T $(T v) { return v; }", "source"),
        (
            "became_consteval",
            "template <class T> consteval T $(T v) { return v; }",
            "source",
        ),
        (
            "parameter_renamed",
            "template <class V> constexpr V $(V v) { return v; }",
            "none",
        ),
    ):
        consteval = how == "became_consteval"
        old = Form(
            "template <class T> constexpr T $(T v) { return v; }",
            "",
            "int v = 3; r = $(v);"
            if consteval
            else 'static_assert($(3) == 3, ""); r = $(3);',
        )
        out.append(
            Step(
                f"cxx_function_template_constexpr_{how}",
                "uninstantiated_template_member",
                old,
                Form(new),
                breaks,
                {
                    "dropped": "the call is no longer a constant expression",
                    "became_consteval": "a call with a run-time argument is ill-formed",
                    "parameter_renamed": "a template parameter's name is not a contract",
                }[how],
                kinds=(
                    ("FUNC_BECAME_CONSTEVAL",)
                    if consteval
                    else ("FUNC_CONSTEXPR_REMOVED",)
                )
                if breaks != "none"
                else (),
                sibling="cxx_function_template_constexpr_"
                + ("dropped" if breaks == "none" else "parameter_renamed"),
                since=202002 if consteval else 201103,
                constructs=("template",),
                edit_classes=("template/definition_changed",),
                fixture="cxx_function_template_consteval"
                if consteval
                else "cxx_function_template_constexpr",
            )
        )
    box = "template <class T> struct $_x { T v; };\n"
    result = Form(
        box + "template <class T> $_x<T> $(T v) { $_x<T> b = {v}; return b; }",
        "",
        "$_x<int> b = $(3); r = b.v;",
    )
    out += [
        Step(
            "cxx_function_template_result_argument_changed",
            "template_result",
            result,
            Form(
                box + "template <class T> $_x<const T> $(T v) "
                "{ $_x<const T> b = {v}; return b; }"
            ),
            "source",
            "the result converts to no old variable; the pattern has no symbol",
            kinds=(
                "TEMPLATE_RETURN_TYPE_CHANGED FUNC_RETURN_CHANGED "
                "INLINE_FUNCTION_REMOVED",
            ),
            sibling="cxx_function_template_result_respelled",
            constructs=("template",),
            edit_classes=("template/definition_changed",),
            fixture="cxx_function_template_result",
        ),
        Step(
            "cxx_function_template_result_respelled",
            "template_result",
            result,
            Form(
                box + "template <class T> auto $(T v) -> $_x<T> "
                "{ $_x<T> b = {v}; return b; }"
            ),
            "none",
            "a trailing return type names the same result",
            sibling="cxx_function_template_result_argument_changed",
            constructs=("template",),
            edit_classes=("template/definition_changed",),
            fixture="cxx_function_template_result",
        ),
    ]
    vec = "template <class T, int N> struct $_v { T d[N]; };\n"
    use = "$_v<int, 4> v; v.d[1] = 3; r = $(&v);"

    def exported(param: str, before: str = "", extra: str = "") -> Form:
        return Form(
            f"{vec}{before}int $({param} *p);{extra}",
            f"int $({param} *p) {{ return p->d[1]; }}",
            use,
        )

    base = exported("$_v<int, 4>")
    for how, param, before, extra in (
        (
            "alias_template",
            "$_v4<int>",
            "template <class T> using $_v4 = $_v<T, 4>;\n",
            "",
        ),
        ("constant_expression", "$_v<$_I, 2 + 2>", "using $_I = int;\n", ""),
        (
            "inline_use_of_other_arguments",
            "$_v<int, 4>",
            "",
            "\ninline int $_w() { $_v<int, 8> w = {{0}}; return w.d[0]; }",
        ),
    ):
        out.append(
            Step(
                f"cxx_template_argument_{how}",
                "respelled_type"
                if how != "inline_use_of_other_arguments"
                else "template_use",
                base,
                exported(param, before, extra),
                "none",
                "one specialization, one mangled name"
                if how != "inline_use_of_other_arguments"
                else "another specialization in a header body changes no declaration "
                "of the template",
                sibling="cxx_template_argument_changed",
                constructs=("template",),
                edit_classes=("template/argument_renamed",),
                fixture="cxx_template_argument",
                point={"spelling": how},
            )
        )
    out.append(
        Step(
            "cxx_template_argument_changed",
            "template_use",
            base,
            exported("$_v<int, 8>"),
            "binary",
            "another specialization is another type and another mangled name",
            kinds=("FUNC_PARAMS_CHANGED FUNC_REMOVED FUNC_REMOVED_ELF_ONLY",),
            sibling="cxx_template_argument_alias_template",
            constructs=("template",),
            edit_classes=("template/argument_renamed",),
            fixture="cxx_template_argument",
            point={"spelling": "another_argument"},
        )
    )
    return out


def template_steps() -> tuple[Step, ...]:
    return (*_head_steps(), *_default_steps(), *_pattern_steps())
