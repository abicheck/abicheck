"""Preserving clients for disputed single-header edits and their compiler probe manifests."""

PROJECT_CONTROLS = {
    "using-overload": "void use(D d){d.f(1); d.B::f();}",
    "retarget-namespace-alias": "A::X item;",
    "remove-using-directive": "api::X item;",
    "dynamic-throw-contract": "void use(){f();}",
    "override-exception-list": "struct D:B{void f() throw(int) override;};",
    "conditional-noexcept": "void use(){f();}",
    "lookup-original-namespace": "A::X item;",
    "instantiate-in-header": "S<int> item;",
    "rename-namespace-alias": "namespace client=impl;",
    "change-namespace-import": "A::X item;",
    "change-qualified-namespace": "A::N::X item;",
    "public-header-name": '#include "api_bits.hpp"\nstatic_assert(api_bits>=8,"bits");',
    "preprocessor-control-line": '#ifdef API\nstatic_assert(API==1,"value");\n#endif',
    "remove-header-guard": "S item;",
    "deduction-guide": "S<long> use(){return S<long>(1);}",
    "constraint": "void use(){f(1);}",
    "concept": "static_assert(C<int>);",
    "designated-init": "S s{.x=1};",
}


def probe_manifest(edit, include, *, standard=None, extra_includes=()):
    dialect = "-std=" + (standard or f"c++{edit.since % 100}")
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
            for name, body in (
                ("client", edit.client),
                ("sibling", PROJECT_CONTROLS[edit.name]),
            )
        ],
    }
