"""Common edits of a library whose interface uses standard types.

Separate from ``cxx_common``: every fixture here makes the header parse the
standard library. The library owns none of these types, so an edit that only
starts or stops mentioning one changes nothing the library promises.
"""

from __future__ import annotations

from abiforge.model.common_edits import Form, Seed, Step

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
                point={"type": name},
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
                point={"type": name},
            ),
        ]
    return out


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
        "$ c; r = $_run(&c);",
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
                + "\nint $_more(std::pair<int, short> p) { return p.first; }",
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
                name.source + "\nstd::string $(int n) { return std::string(n, 'a'); }",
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
            sibling="cxx_implementation_dropped_export",
            # The code may need a newer C++ runtime than before, which is a risk.
            verdict=("NO_CHANGE", "COMPATIBLE_WITH_RISK"),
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
            constructs=("class",),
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
            kinds=("INLINE_FUNCTION_REMOVED FUNC_REMOVED DECLARATION_RENAMED",),
            sibling="cxx_functor_first_used_in_header",
            silent="the client passes the object and does not call it",
            constructs=("class",),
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
            constructs=("class",),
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
            constructs=("class",),
            fixture="cxx_std_private",
        ),
    ]


CXX_COMMON_STD = Seed(
    name="cxx_common_std",
    lang="c++",
    steps=(*_alias_steps(), *_std_steps()),
    prologue=(
        "#include <cstddef>",
        "#include <list>",
        "#include <map>",
        "#include <string>",
        "#include <utility>",
        "#include <vector>",
    ),
)
