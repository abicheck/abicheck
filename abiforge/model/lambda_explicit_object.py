"""Ordinary, static, and explicit-object lambda pointer signatures."""

from __future__ import annotations

from enum import IntEnum

from .lambda_static import ALIAS as ALIAS, CATEGORIES


class Form(IntEnum):
    MEMBER = 0
    STATIC = 1
    EXPLICIT_OBJECT = 2


Variant = tuple[Form, bool]
KINDS = ("member", "static", "explicit_object")
POINTER_FORMS = (*CATEGORIES, "function pointer with explicit object parameter")
HEADS = ("lambda-declarator", "parameter-declaration")
CLIENTS = (
    "int use() { return anchor(); }",
    "using Owner = api::Callback; "
    "static_assert(std::is_same_v<decltype(&Owner::operator()),int (Owner::*)(int) const>);",
    "static_assert(std::is_same_v<decltype(&api::Callback::operator()),int (*)(int)>);",
    "static_assert(std::is_same_v<decltype(&api::Callback::operator()),"
    "int (*)(const api::Receiver&, int)>);",
)
DECLARATORS = (
    ("(int n)", "(int n) /* implicit object */"),
    ("(int n) static constexpr", "(int n) constexpr static"),
    ("(this const Receiver& self, int n)", "(this Receiver const &self, int n)"),
)


def header(form: Form, alternate: bool) -> str:
    return (
        "namespace api {\n"
        "struct Receiver {};\n"
        f"using Callback = decltype([]{DECLARATORS[form][alternate]} {{ return n + 1; }});\n"
        "}\n"
        "namespace unchanged { using Callback = decltype([](int n) { return n + 1; }); }\n"
        'extern "C" int anchor();\n'
    )


def accepts(form: Form, client: int) -> bool:
    return client == 0 or client == form + 1
