"""Concrete and deduced receivers on direct C++23 lambda aliases."""

from __future__ import annotations

from enum import IntEnum

from . import lambda_deduced_object as deduced

KINDS = (
    *deduced.KINDS,
    deduced.CONST_LVALUE_KIND,
    "lvalue_explicit_object",
    "volatile_lvalue_explicit_object",
    "const_volatile_lvalue_explicit_object",
    "value_explicit_object",
    "const_rvalue_explicit_object",
    "volatile_rvalue_explicit_object",
    "const_volatile_rvalue_explicit_object",
)
DECLARATION_FORMS = (
    *deduced.DECLARATION_FORMS,
    deduced.CONST_LVALUE_FORM,
    "function template with unqualified lvalue explicit object parameter",
    "function template with volatile lvalue explicit object parameter",
    "function template with const volatile lvalue explicit object parameter",
    "function template with by-value explicit object parameter",
    "function template with const rvalue explicit object parameter",
    "function template with volatile rvalue explicit object parameter",
    "function template with const volatile rvalue explicit object parameter",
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
    VALUE = 6
    CONST_RVALUE = 7
    VOLATILE_RVALUE = 8
    CONST_VOLATILE_RVALUE = 9


State = tuple[Form, bool]
BASE_FORMS = (Form.CONCRETE, Form.FORWARDING, Form.CONST_LVALUE)
LVALUE_FORMS = (
    *BASE_FORMS,
    Form.LVALUE,
    Form.VOLATILE_LVALUE,
    Form.CONST_VOLATILE_LVALUE,
)
_RECEIVER_MODIFIERS = {
    Form.LVALUE: ("", "&"),
    Form.VOLATILE_LVALUE: ("volatile", "&"),
    Form.CONST_VOLATILE_LVALUE: ("const volatile", "&"),
    Form.VALUE: ("", ""),
    Form.CONST_RVALUE: ("const", "&&"),
    Form.VOLATILE_RVALUE: ("volatile", "&&"),
    Form.CONST_VOLATILE_RVALUE: ("const volatile", "&&"),
}


def _pointer_client(name: str, argument: str, receiver: str) -> tuple[str, str]:
    return (
        f"template<class C> concept {name} = requires {{\n"
        f"    {{ &C::template operator()<{argument}> }}\n"
        f"        -> std::same_as<int (*)({receiver}, int)>;\n"
        "};\n",
        f"static_assert({name}<api::Callback>);",
    )


def _receiver(qualifiers: str, reference: str) -> str:
    return f"{qualifiers} api::Receiver".strip() + reference


_DEDICATED_LVALUE = tuple(
    _pointer_client(f"Has{form.name}", "api::Receiver", _receiver(cv, ref))
    for form, (cv, ref) in _RECEIVER_MODIFIERS.items()
    if form in LVALUE_FORMS
)
_DEDICATED_VALUE_AND_RVALUE = tuple(
    _pointer_client(f"Has{form.name}", "api::Receiver", _receiver(cv, ref))
    for form, (cv, ref) in _RECEIVER_MODIFIERS.items()
    if form not in LVALUE_FORMS
)
_SHARED = tuple(
    _pointer_client(f"HasReference{form.name}", _receiver(cv, ref), _receiver(cv, ref))
    for form, (cv, ref) in _RECEIVER_MODIFIERS.items()
    if ref == "&" and cv
)
QUALIFIERS_PREAMBLE = CLIENT_PREAMBLE + "".join(
    definition for definition, _ in (*_DEDICATED_LVALUE, *_SHARED)
)
QUALIFIERS_CLIENTS = (
    *CLIENTS[:4],
    *(client for _, client in _DEDICATED_LVALUE),
    *CLIENTS[4:],
    *(client for _, client in _SHARED),
)
ALL_PREAMBLE = QUALIFIERS_PREAMBLE + "".join(
    definition for definition, _ in _DEDICATED_VALUE_AND_RVALUE
)
ALL_CLIENTS = (
    *QUALIFIERS_CLIENTS[: len(LVALUE_FORMS) + 1],
    *(client for _, client in _DEDICATED_VALUE_AND_RVALUE),
    *QUALIFIERS_CLIENTS[len(LVALUE_FORMS) + 1 :],
)


def header(state: State) -> str:
    form, alternate = state
    if form in BASE_FORMS:
        contents = deduced.header(
            (form != Form.CONCRETE, alternate), const_receiver=form == Form.CONST_LVALUE
        )
    else:
        cv, ref = _RECEIVER_MODIFIERS[form]
        template = "<class Self>" if alternate else ""
        receiver = f"Self {cv}".strip() if alternate else f"{cv} auto".strip()
        contents = deduced.header_with_declarator(
            f"{template}(this {receiver}{ref} self, int n)"
        )
    return contents + (
        "namespace unrelated {\n"
        "struct constSelf {};\n"
        "using Callback = decltype([]<class Self>(this constSelf&, int n) { return n; });\n"
        "}\n"
    )


def accepts(form: Form, client: int, form_count: int) -> bool:
    if client <= form_count:
        return client == 0 or client == form + 1
    return form != Form.CONCRETE
