"""Direct C++23 lambda aliases with distinct call-operator pointer categories."""

from __future__ import annotations

HEADS = ("lambda-specifier", "lambda-specifier-seq")
MIN_EDITION = 2023
ALIAS = "api::Callback"
CATEGORIES = ("member function pointer", "function pointer")
CLIENTS = (
    "int use(int n) { return api::Callback{}(n); }",
    "static_assert(std::is_member_function_pointer_v<decltype(&api::Callback::operator())>);",
    "using Pointer = decltype(&api::Callback::operator()); "
    "static_assert(std::is_pointer_v<Pointer> && std::is_function_v<std::remove_pointer_t<Pointer>>);",
)
CONST_CLIENT = (
    "int use(const api::Callback& callback) { return callback.operator()(1); }"
)


def header(static: bool, alternate: bool) -> str:
    specifier = (
        ("constexpr static" if alternate else "static constexpr")
        if static
        else ("mutable" if alternate else "")
    )
    return (
        "namespace api {\n"
        f"using Callback = decltype([](int n) {specifier} {{ return n + 1; }});\n"
        "}\n"
        "namespace unchanged { using Callback = decltype([](int n) { return n + 1; }); }\n"
        'extern "C" int anchor();\n'
    )


def accepts(static: bool, client: int) -> bool:
    return client == 0 or (client == 2) == static
