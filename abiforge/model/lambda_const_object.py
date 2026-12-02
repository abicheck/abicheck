"""Concrete, forwarding, and const lvalue receivers on C++23 lambda aliases."""

from __future__ import annotations

from enum import IntEnum

from . import lambda_deduced_object as deduced

KINDS = (*deduced.KINDS, deduced.CONST_LVALUE_KIND)
DECLARATION_FORMS = (*deduced.DECLARATION_FORMS, deduced.CONST_LVALUE_FORM)
CLIENT_PREAMBLE = (
    deduced.CLIENT_PREAMBLE
    + """\
template<class C> concept HasConstReceiverValue = requires {
    { &C::template operator()<api::Receiver> }
        -> std::same_as<int (*)(const api::Receiver&, int)>;
};
template<class C> concept HasConstLvalue = requires {
    { &C::template operator()<const api::Receiver&> }
        -> std::same_as<int (*)(const api::Receiver&, int)>;
};
"""
)
CLIENTS = (
    deduced.CLIENTS[0],
    deduced.CLIENTS[1],
    deduced.CLIENTS[3],
    "static_assert(HasConstReceiverValue<api::Callback>);",
    deduced.CLIENTS[2],
    "static_assert(HasConstLvalue<api::Callback>);",
)


class Form(IntEnum):
    CONCRETE = 0
    FORWARDING = 1
    CONST_LVALUE = 2


State = tuple[Form, bool]


def header(state: State) -> str:
    form, alternate = state
    return deduced.header(
        (form != Form.CONCRETE, alternate), const_receiver=form == Form.CONST_LVALUE
    ) + (
        "namespace unrelated {\n"
        "struct constSelf {};\n"
        "using Callback = decltype([]<class Self>(this constSelf&, int n) { return n; });\n"
        "}\n"
    )


def accepts(form: Form, client: int) -> bool:
    if client < 4:
        return client == 0 or client == form + 1
    return form != Form.CONCRETE
