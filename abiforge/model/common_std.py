"""Common edits of a library whose interface uses standard types.

Separate from ``cxx_common``: every fixture here makes the header parse the
standard library. The library owns none of these types, so an edit that only
starts or stops mentioning one changes nothing the library promises.
"""

from __future__ import annotations

from dataclasses import replace

from abiforge.model.common_edits import Form, Seed, Step
from abiforge.model.common_names import alias_definition_steps
from abiforge.model.common_templates import TEMPLATE_KEPT

_ALIASES: dict[str, tuple[str, str, str, str, str]] = {
    # name -> (type, alias declaration, alias, another type, client argument)
    "vector_of_int": (
        "std::vector<int>",
        "using $_a = std::vector<int>;",
        "$_a",
        "std::vector<long>",
        "std::vector<int> v(3, 1);",
    ),
    "string": (
        "std::string",
        "typedef std::string $_a;",
        "$_a",
        "std::vector<char>",
        'std::string v("abc");',
    ),
    "default_argument": (
        "std::vector<short>",
        "",
        "std::vector<short, std::allocator<short> >",
        "std::vector<char16_t>",
        "std::vector<short> v(3, 1);",
    ),
}


#: What a field of each type becomes: old programs read another number of elements.
_OTHER_FIELD = {
    "vector_of_int": "std::vector<long>",
    "string": "std::vector<char>",
    "default_argument": "std::vector<long>",
}


def _field_steps() -> list[Step]:
    out = []
    for name, (spelled, alias, new, _, _) in _ALIASES.items():

        def form(text: str, before: str = "") -> Form:
            return Form(
                (before + "\n" if before else "")
                + f"struct $ {{ {text} v; int last; }};\nvoid $_fill($ *p);",
                "void $_fill($ *p) { p->v.assign(3, 1); p->last = 4; }",
                "$ s; $_fill(&s); r = (int)s.v.size() * 10 + s.last;",
            )

        fixture = f"cxx_std_field_{name}"
        out += [
            Step(
                f"{fixture}_respelled",
                "respelled_type",
                form(spelled),
                form(new, alias),
                "none",
                "the field keeps its standard type",
                sibling=f"{fixture}_changed",
                constructs=("typedef",),
                edit_classes=("typedef/respelled",),
                fixture=fixture,
                point={"type": name, "slot": "field"},
            ),
            Step(
                f"{fixture}_changed",
                "respelled_type",
                form(spelled),
                form(_OTHER_FIELD[name]),
                "binary",
                "the field has another type, and no symbol names it",
                kinds=("TYPE_FIELD_TYPE_CHANGED",),
                sibling=f"{fixture}_respelled",
                constructs=("typedef",),
                edit_classes=("typedef/retarget_size_change",),
                fixture=fixture,
                point={"type": name, "slot": "field"},
            ),
        ]
    return out


def _alias_steps() -> list[Step]:
    out = []
    for name, (spelled, alias, new, other, client) in _ALIASES.items():

        def form(text: str, before: str = "") -> Form:
            return Form(
                (before + "\n" if before else "") + f"int $(const {text} &v);",
                f"int $(const {text} &v) {{ return (int)v.size(); }}",
                f"{client} r = $(v);",
            )

        fixture = f"cxx_std_{name}"
        out += [
            Step(
                f"{fixture}_respelled",
                "respelled_type",
                form(spelled),
                form(new, alias),
                "none",
                "the same standard type and the same mangled name",
                sibling=f"{fixture}_changed",
                constructs=("typedef",),
                edit_classes=("typedef/respelled",),
                fixture=fixture,
                point={"type": name, "slot": "parameter"},
            ),
            Step(
                f"{fixture}_changed",
                "respelled_type",
                form(spelled),
                form(other),
                "binary",
                "another type: the old entry point is gone",
                kinds=("FUNC_PARAMS_CHANGED FUNC_REMOVED FUNC_REMOVED_ELF_ONLY",),
                sibling=f"{fixture}_respelled",
                constructs=("typedef",),
                edit_classes=("typedef/retarget_size_change",),
                fixture=fixture,
                point={"type": name, "slot": "parameter"},
            ),
        ]
    return out


def _argument_steps() -> list[Step]:
    """Other arguments of a standard template at one use."""

    def private(argument: str) -> Form:
        return Form(
            "class $ { public: int g(); private: void h(const " + argument + " &); };",
            "int $::g() { return 1; }",
            "$ c; r = c.g();",
        )

    def inline(argument: str) -> Form:
        return Form(
            "struct $_d { void operator()(int *p) const { delete p; } };\nint $();\n"
            f"inline int $_in() {{ {argument} p(new int(3)); return *p; }}",
            "int $() { return 1; }",
            "r = $_in();",
        )

    def exported(argument: str) -> Form:
        return Form(
            f"int $(const {argument} &m);",
            f"int $(const {argument} &m) {{ return m.begin()->first; }}",
            "std::map<int, int> m; m[1] = 1; m[2] = 2; r = $(m);",
        )

    risk = ("NO_CHANGE", "COMPATIBLE_WITH_RISK")
    return [
        Step(
            f"cxx_std_argument_{name}",
            "template_use",
            old,
            new,
            breaks,
            why,
            kinds=("FUNC_PARAMS_CHANGED FUNC_REMOVED FUNC_REMOVED_ELF_ONLY",)
            if breaks != "none"
            else (),
            forbids=TEMPLATE_KEPT,
            sibling="cxx_std_argument_"
            + (
                "comparator_in_signature"
                if breaks == "none"
                else "tuple_in_private_method"
            ),
            verdict=risk if breaks == "none" else None,
            constructs=("template",),
            edit_classes=("template/argument_renamed",),
            point={"use": name},
        )
        for name, old, new, breaks, why in (
            (
                "tuple_in_private_method",
                private("std::tuple<int>"),
                private("std::tuple<int, int>"),
                "none",
                "no client can call the method, and std::tuple takes any number of types",
            ),
            (
                "deleter_in_inline_body",
                inline("std::unique_ptr<int>"),
                inline("std::unique_ptr<int, $_d>"),
                "none",
                "the deleter is written out inside one body",
            ),
            (
                "comparator_in_signature",
                exported("std::map<int, int>"),
                exported("std::map<int, int, std::greater<int> >"),
                "binary",
                "another specialization, another mangled name; std::map kept its default",
            ),
        )
    ]


def _std_steps() -> list[Step]:
    pair_param = Form(
        "int $(std::pair<int, short> p);",
        "int $(std::pair<int, short> p) { return p.second; }",
        "std::pair<int, short> p(1, 2); r = $(p);",
    )
    last_use = Form(
        "struct $ { std::vector<int>::size_type n; int last; };\nint $_get(const $ *s);",
        "int $_get(const $ *s) { return s->last; }",
        "$ s; s.n = 1; s.last = 3; r = $_get(&s);",
    )
    name = Form("const char *$();", 'const char *$() { return "abc"; }', "r = $()[1];")
    internal = Form("int $(int v);", "int $(int v) { return v + 1; }", "r = $(2);")
    functor = Form(
        "struct $ { bool operator()(int a, int b) const { return a < b; } };\n"
        "int $_run(const $ *c);",
        "int $_run(const $ *c) { return (*c)(1, 2); }",
        "$ c; r = $_run(&c) + c(1, 2);",
    )
    private = Form(
        'class $ { public: $(); int v; private: __attribute__((visibility("hidden"))) void fill(std::list<int> &l); };',
        "$::$() : v(3) {}\nvoid $::fill(std::list<int> &l) { l.clear(); }",
        "$ s; r = s.v;",
    )
    return [
        Step(
            "cxx_std_type_first_instantiated",
            "first_use_of_standard_type",
            pair_param,
            Form(
                pair_param.header
                + "\nint $_more(std::pair<int, short> p = std::pair<int, short>());",
                pair_param.source
                + "\nCM_EXPORT int $_more(std::pair<int, short> p) { return p.first; }",
            ),
            "none",
            "a default argument makes the header instantiate a type it already used",
            sibling="cxx_std_pair_argument_changed",
            # The added function takes a standard type by value, which is a risk.
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("function",),
            edit_classes=("function/function_added",),
            fixture="cxx_std_pair",
        ),
        Step(
            "cxx_std_pair_argument_changed",
            "first_use_of_standard_type",
            pair_param,
            Form(
                pair_param.header.replace("short", "long"),
                pair_param.source.replace("short", "long"),
            ),
            "binary",
            "another specialization, another mangled name",
            kinds=("FUNC_PARAMS_CHANGED FUNC_REMOVED FUNC_REMOVED_ELF_ONLY",),
            sibling="cxx_std_type_first_instantiated",
            constructs=("function",),
            edit_classes=("function/param_retyped",),
            fixture="cxx_std_pair",
        ),
        Step(
            "cxx_std_member_type_spelled_out",
            "system_typedef_unmentioned",
            last_use,
            Form(
                last_use.header.replace("std::vector<int>::size_type", "std::size_t"),
                last_use.source,
            ),
            "none",
            "the same type; the library never owned the standard one it stops naming",
            sibling="cxx_std_member_type_narrowed",
            constructs=("typedef",),
            edit_classes=("typedef/respelled",),
            fixture="cxx_std_member_type",
        ),
        Step(
            "cxx_std_member_type_narrowed",
            "system_typedef_unmentioned",
            last_use,
            Form(
                last_use.header.replace(
                    "std::vector<int>::size_type", "unsigned short"
                ),
                last_use.source,
            ),
            "binary",
            "the member shrinks",
            kinds=("TYPE_FIELD_TYPE_CHANGED TYPE_SIZE_CHANGED",),
            sibling="cxx_std_member_type_spelled_out",
            constructs=("typedef",),
            edit_classes=("typedef/retarget_size_change",),
            fixture="cxx_std_member_type",
        ),
        Step(
            "cxx_result_became_std_string",
            "standard_result_type",
            name,
            Form("std::string $();", 'std::string $() { return "abc"; }'),
            "binary",
            "the result moves to memory the caller provides, under an ABI-tagged symbol",
            kinds=("FUNC_RETURN_CHANGED FUNC_REMOVED FUNC_REMOVED_ELF_ONLY",),
            # Both sides are built with one setting of _GLIBCXX_USE_CXX11_ABI.
            forbids=("GLIBCXX_DUAL_ABI_CHANGED", "ABI_TAG_CHANGED"),
            sibling="cxx_result_function_gained_overload",
            constructs=("function",),
            edit_classes=("function/return_retyped",),
            fixture="cxx_std_result",
        ),
        Step(
            "cxx_result_function_gained_overload",
            "standard_result_type",
            name,
            Form(
                name.header + "\nstd::string $(int n);",
                name.source
                + "\nCM_EXPORT std::string $(int n) { return std::string(n, 'a'); }",
            ),
            "none",
            "an overload with other parameters",
            sibling="cxx_result_became_std_string",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            constructs=("function",),
            edit_classes=("function/overload_added",),
            fixture="cxx_std_result",
        ),
        Step(
            "cxx_implementation_uses_std_map",
            "standard_type_in_implementation",
            internal,
            Form(
                internal.header,
                "int $(int v) { std::map<int, std::string> m; m[v] = std::string(40, 'a'); "
                "return v + (int)m.size(); }",
            ),
            "none",
            "the header and every exported function are the same; weak template copies "
            "the compiler emits are nobody's interface",
            # The weak copies in the export table are news, not a risk: a linked-in
            # dependency would be one. So nothing above COMPATIBLE is right.
            verdict=("NO_CHANGE", "COMPATIBLE"),
            sibling="cxx_implementation_dropped_export",
            constructs=("function",),
            edit_classes=("function/body_change",),
            fixture="cxx_std_internal",
        ),
        Step(
            "cxx_implementation_dropped_export",
            "standard_type_in_implementation",
            internal,
            Form(internal.header),
            "binary",
            "the declared function is no longer defined",
            kinds=("FUNC_REMOVED FUNC_REMOVED_ELF_ONLY FUNC_VISIBILITY_CHANGED",),
            sibling="cxx_implementation_uses_std_map",
            constructs=("function",),
            edit_classes=("function/function_removed",),
            fixture="cxx_std_internal",
        ),
        *_argument_steps(),
        Step(
            "cxx_functor_first_used_in_header",
            "first_use_of_implicit_member",
            functor,
            Form(
                functor.header
                + "\ninline int $_count() { std::map<int, int, $> m; return (int)m.size(); }",
                functor.source,
            ),
            "none",
            "the functor's text is unchanged; the container default-constructs it",
            sibling="cxx_functor_call_removed",
            edit_classes=("inline_function/inline_added",),
            fixture="cxx_std_functor",
        ),
        Step(
            "cxx_functor_call_removed",
            "first_use_of_implicit_member",
            functor,
            Form(
                "struct $ { bool less(int a, int b) const { return a < b; } };\n"
                "int $_run(const $ *c);",
                "int $_run(const $ *c) { return c->less(1, 2); }",
            ),
            "source",
            "the object is no longer callable",
            kinds=(
                "INLINE_FUNCTION_REMOVED FUNC_REMOVED FUNC_REMOVED_ELF_ONLY "
                "DECLARATION_RENAMED",
            ),
            sibling="cxx_functor_first_used_in_header",
            edit_classes=("operator_function/member_operator_removed",),
            fixture="cxx_std_functor",
        ),
        Step(
            "cxx_private_method_left_std_list",
            "standard_type_unmentioned",
            private,
            Form(
                private.header.replace("std::list<int> &l", "int *l, int n"),
                private.source.replace("std::list<int> &l", "int *l, int n").replace(
                    "l.clear();", "while (n) l[--n] = 0;"
                ),
            ),
            "none",
            "nobody outside the class can call the method, and <list> still declares "
            "the type it stops naming",
            sibling="cxx_public_member_retyped_beside_std",
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
            edit_classes=("method/param_retyped",),
            fixture="cxx_std_private",
        ),
        Step(
            "cxx_public_member_retyped_beside_std",
            "standard_type_unmentioned",
            private,
            Form(
                private.header.replace("int v;", "float v;"),
                private.source,
            ),
            "binary",
            "a public member changes its representation",
            kinds=("TYPE_FIELD_TYPE_CHANGED",),
            sibling="cxx_private_method_left_std_list",
            edit_classes=("struct/retype_same_layout",),
            fixture="cxx_std_private",
        ),
    ]


# MinGW auto-exports out-of-line template instantiations, even when the
# implementation alone uses them. Export the public definitions explicitly,
# as the visibility pragma in the installed header does on ELF.
_DLL_EXPORT = (
    "#ifdef __MINGW32__",
    "#define CM_EXPORT __declspec(dllexport)",
    "#else",
    "#define CM_EXPORT",
    "#endif",
)


def _public_definitions(step: Step) -> Step:
    """Each form defines its public entry first, then any private helpers.
    Additional overloads and entry points carry CM_EXPORT at their definitions.
    """

    def exported(form: Form) -> Form:
        return replace(form, source="CM_EXPORT " + form.source) if form.source else form

    return replace(step, old=exported(step.old), new=exported(step.new))


CXX_COMMON_STD = Seed(
    name="cxx_common_std",
    lang="c++",
    steps=tuple(
        map(
            _public_definitions,
            (
                *_alias_steps(),
                *_field_steps(),
                *_std_steps(),
                *alias_definition_steps("c++"),
            ),
        )
    ),
    prologue=(
        "#include <cstddef>",
        "#include <functional>",
        "#include <list>",
        "#include <map>",
        "#include <memory>",
        "#include <string>",
        "#include <tuple>",
        "#include <utility>",
        "#include <vector>",
    ),
    source_prologue=(
        *_DLL_EXPORT,
        # The library uses the C++ runtime on both sides, so an edit of its code
        # adds no runtime requirement of its own.
        "__attribute__((used)) static int cm_runtime(long v) {",
        "  std::map<long, std::string> m; m[v] = std::string(40, 'a');",
        "  std::list<long> l(3, v); std::vector<long> n(3, v); n.push_back(v);",
        "  return (int)(m.size() + l.size() + n.size());",
        "}",
    ),
)


def _swapped_steps() -> tuple[Step, ...]:
    # Both implementations allocate an integer and move a map. Otherwise a
    # change in MinGW runtime imports can obscure the private type changes.
    old = Form(
        "int $(int v);",
        "int $(int v) { using Entry = std::pair<int, int>; "
        "std::unique_ptr<int> u(new int(1)); "
        "std::map<int, int> a, b; a[v] = *u; b = std::move(a); "
        "Entry p(v, b[v]), q; q = p; q = std::move(p); "
        "return q.first + q.second; }",
        "r = $(2);",
    )
    return (
        Step(
            "cxx_implementation_swapped_containers",
            "standard_type_in_implementation",
            old,
            Form(
                old.header,
                "int $(int v) { using Entry = std::tuple<int, long>; "
                "std::map<int, long> a, b; a[v] = 1; b = std::move(a); "
                "Entry p(v, b[v]), q; q = p; q = std::move(p); "
                "std::unique_ptr<int> u(new int(std::get<1>(q))); "
                "return std::get<0>(q) + *u; }",
            ),
            "none",
            "debug info records other standard templates and other private aliases of "
            "one name; the library owns none of them",
            forbids=("HANDLE_TYPE_CHANGED", *TEMPLATE_KEPT),
            sibling="cxx_implementation_with_containers_dropped_export",
            verdict=("NO_CHANGE", "COMPATIBLE"),
            constructs=("function",),
            edit_classes=("function/body_change",),
            fixture="cxx_implementation_swapped",
        ),
        Step(
            "cxx_implementation_with_containers_dropped_export",
            "standard_type_in_implementation",
            old,
            Form(old.header),
            "binary",
            "the public function is no longer exported",
            kinds=("FUNC_VISIBILITY_CHANGED FUNC_REMOVED FUNC_REMOVED_ELF_ONLY",),
            sibling="cxx_implementation_swapped_containers",
            constructs=("function",),
            edit_classes=("function/function_removed",),
            fixture="cxx_implementation_swapped",
        ),
    )


#: A library that uses standard types in its code only. It is a seed of its own:
#: every other use would keep the aliases of one name that the edit replaces.
CXX_COMMON_BODY = Seed(
    name="cxx_common_body",
    lang="c++",
    steps=tuple(map(_public_definitions, _swapped_steps())),
    source_prologue=(
        *_DLL_EXPORT,
        # Keep automatic exports disabled even when the sole API is removed.
        "#ifdef __MINGW32__",
        'extern "C" CM_EXPORT int cm_runtime_version() { return 1; }',
        "#endif",
        "#include <map>",
        "#include <memory>",
        "#include <tuple>",
        "#include <utility>",
    ),
)
