"""Frozen source clients and paired compiler manifests for registered single-factor edits."""

from .single_factor_edits import ParameterEdit

PROJECT_CONTROLS = {
    "friend-template-grant-removed": (
        "int keep(const api::Node<int, false> &value) { return value.stable(); }"
    ),
    "partial-anonymous-union-split": "static_assert(sizeof(Storage<int, 1>) == 2 * sizeof(int));",
    "nested-anonymous-aggregate": (
        "static_assert(sizeof(Storage) == 8 && alignof(Storage) == 1); "
        "static_assert(__builtin_offsetof(Storage, first) == 0); "
        "static_assert(__builtin_offsetof(Storage, second) == 2); "
        "static_assert(__builtin_offsetof(Storage, third) == 4); "
        "static_assert(__builtin_offsetof(Storage, bytes) == 0);"
    ),
    "partial-dependent-layout-growth": "static_assert(sizeof(Sequence<1, 3, 5>) == sizeof(int));",
    "partial-void-t-comparison": "static_assert(Probe<int, int>::value);",
    "partial-qualified-nested-type-pack": (
        "int keep() { svs::Node<svs::right::Tuple<int, double>> n; return n.removed; }"
    ),
    "partial-void-t-predicate": "static_assert(Category<Both>::value);",
    "using-overload": "void use(D d){d.f(1); d.B::f();}",
    "retarget-namespace-alias": "A::X item;",
    "remove-using-directive": "api::X item;",
    "dynamic-throw-contract": "void use(){f();}",
    "override-exception-list": "struct D:B{void f() throw(int) override;};",
    "conditional-noexcept": "void use(){f();}",
    "lookup-original-namespace": "A::X item;",
    "instantiate-in-header": "S<int> item;",
    "explicit-dependent-enum-value": (
        "int sibling(S<ns::Other, ns::Other::first> value) { return value.removed; }"
    ),
    "explicit-macro-inline-enum": (
        "int sibling(S<ns::Tag::second> value) { return value.removed; }"
    ),
    "explicit-enum-layout-growth": (
        'static_assert(sizeof(S<ns::Other, ns::Other::first>) == 1, "sibling size");'
        'static_assert(sizeof(Native<signed char>) == 1, "aliased specialization size");'
    ),
    "explicit-bool-argument": "int sibling(S<false> value){return value.removed;}",
    "explicit-type-pack": (
        "int empty(S<> value){return value.removed;} "
        "int reordered(S<char, int> value){return value.removed;}"
    ),
    "remove-enum-import-from-explicit-specialization": (
        "static_assert(api::Renderer<Mode>::idle == Mode::idle);"
    ),
    "preserve-inherited-enum-import-in-explicit-specialization": (
        "static_assert(api::Renderer<Mode>::idle == Mode::idle);"
    ),
    "rename-namespace-alias": "namespace client=impl;",
    "change-namespace-import": "A::X item;",
    "change-qualified-namespace": "A::N::X item;",
    "public-header-name": '#include "api_bits.hpp"\nstatic_assert(api_bits>=8,"bits");',
    "preprocessor-control-line": '#ifdef API\nstatic_assert(API==1,"value");\n#endif',
    "remove-header-guard": "S item;",
    "deduction-guide": "S<long> use(){return S<long>(1);}",
    "remove-deduction-guide": "S<long> use(){return S<long>(1);}",
    "tighten-deduction-guide-constraint": "S<short> use(){return S<short>(1);}",
    "make-deduction-guide-explicit": "S<long> use(){return S(1);}",
    "constraint": "void use(){f(1);}",
    "concept": "static_assert(C<int>);",
    "designated-init": "S s{.x=1};",
    "lambda-init-capture-type": "void sibling(){ (void)factory()(); }",
    "lambda-simple-capture-mode": "void sibling(int& value){ (void)factory(value)(); }",
    "using-declarator-target": "int* sibling = &a::value;",
    "using-declarator-list-shortened": "void sibling(D& d) { d.f(); }",
}


def parameter_client(spelling):
    return f"using Old={spelling}; void (*volatile p)(Old)=&probe; int main(){{return p==nullptr;}}"


def probe_manifest(edit, include, *, standard=None, extra_includes=()):
    dialect = "-std=" + (standard or f"c++{edit.since % 100}")
    if isinstance(edit, ParameterEdit):
        clients = {"client": parameter_client(edit.before)}
    else:
        clients = {"client": edit.client}
        if edit.name in PROJECT_CONTROLS:
            clients["sibling"] = PROJECT_CONTROLS[edit.name]
    return {
        "name": edit.name,
        "release_root": str(include),
        "configurations": [
            {
                "id": ident,
                "compiler": cc,
                "flags": [dialect, "-pedantic-errors"],
                "include_dirs": [str(path) for path in (include, *extra_includes)],
            }
            for ident, cc in (("gcc", "g++"), ("clang", "clang++"))
        ],
        "probes": [
            {"name": name, "headers": ["api.hpp"], "body": body}
            for name, body in clients.items()
        ],
    }
