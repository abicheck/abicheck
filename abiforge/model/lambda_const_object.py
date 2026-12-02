"""Concrete, forwarding, and cv-qualified lvalue receivers on C++23 lambda aliases."""

from __future__ import annotations

from enum import IntEnum

from . import lambda_deduced_object as deduced

KINDS = (
    *deduced.KINDS,
    deduced.CONST_LVALUE_KIND,
    "lvalue_explicit_object",
    "volatile_lvalue_explicit_object",
    "const_volatile_lvalue_explicit_object",
)
DECLARATION_FORMS = (
    *deduced.DECLARATION_FORMS,
    deduced.CONST_LVALUE_FORM,
    "function template with unqualified lvalue explicit object parameter",
    "function template with volatile lvalue explicit object parameter",
    "function template with const volatile lvalue explicit object parameter",
)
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
    LVALUE = 3
    VOLATILE_LVALUE = 4
    CONST_VOLATILE_LVALUE = 5


State = tuple[Form, bool]
BASE_FORMS = (Form.CONCRETE, Form.FORWARDING, Form.CONST_LVALUE)
_QUALIFIERS = {
    Form.LVALUE: "",
    Form.VOLATILE_LVALUE: "volatile",
    Form.CONST_VOLATILE_LVALUE: "const volatile",
}


def _pointer_client(name: str, argument: str, receiver: str) -> tuple[str, str]:
    return (
        f"template<class C> concept {name} = requires {{\n"
        f"    {{ &C::template operator()<{argument}> }}\n"
        f"        -> std::same_as<int (*)({receiver}, int)>;\n"
        "};\n",
        f"static_assert({name}<api::Callback>);",
    )


def _reference(qualifiers: str) -> str:
    return f"{qualifiers} api::Receiver".strip() + "&"


_DEDICATED = tuple(
    _pointer_client(f"Has{form.name}", "api::Receiver", _reference(cv))
    for form, cv in _QUALIFIERS.items()
)
_SHARED = tuple(
    _pointer_client(f"HasReference{form.name}", _reference(cv), _reference(cv))
    for form, cv in _QUALIFIERS.items()
    if cv
)
QUALIFIERS_PREAMBLE = CLIENT_PREAMBLE + "".join(
    definition for definition, _ in (*_DEDICATED, *_SHARED)
)
QUALIFIERS_CLIENTS = (
    *CLIENTS[:4],
    *(client for _, client in _DEDICATED),
    *CLIENTS[4:],
    *(client for _, client in _SHARED),
)


def header(state: State) -> str:
    form, alternate = state
    if form in BASE_FORMS:
        contents = deduced.header(
            (form != Form.CONCRETE, alternate), const_receiver=form == Form.CONST_LVALUE
        )
    else:
        cv = _QUALIFIERS[form]
        template = "<class Self>" if alternate else ""
        receiver = f"Self {cv}".strip() if alternate else f"{cv} auto".strip()
        contents = deduced.header_with_declarator(
            f"{template}(this {receiver}& self, int n)"
        )
    return contents + (
        "namespace unrelated {\n"
        "struct constSelf {};\n"
        "using Callback = decltype([]<class Self>(this constSelf&, int n) { return n; });\n"
        "}\n"
    )


def accepts(form: Form, client: int, *, all_lvalue_qualifiers: bool = False) -> bool:
    dedicated_end = len(Form) + 1 if all_lvalue_qualifiers else len(BASE_FORMS) + 1
    if client < dedicated_end:
        return client == 0 or client == form + 1
    return form != Form.CONCRETE
