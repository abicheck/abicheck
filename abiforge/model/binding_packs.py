"""C++26 binding packs with independently selected lengths."""

from __future__ import annotations

from enum import StrEnum

from .structured_bindings import State


class ControlScope(StrEnum):
    IF_CONDITION = "if-condition"
    IF_INIT = "if-init"
    SWITCH_CONDITION = "switch-condition"
    SWITCH_INIT = "switch-init"
    FOR_CONDITION = "for-condition"
    FOR_INIT = "for-init"
    WHILE_CONDITION = "while-condition"
    RANGE_DECLARATION = "range-declaration"
    RANGE_INIT = "range-init"


def header(state: State) -> str:
    first, second, form = state
    small, large = ("shorter", "longer") if form & 1 else ("small", "large")
    attr = " [[maybe_unused]]" if form & 2 else ""
    packs = (small, large)
    return (
        'extern "C" int anchor();\n'
        "namespace fixture {\n"
        "struct Pair { int a; int b; };\n"
        "struct Triple { int a; int b; int c; };\n"
        "inline auto compute(bool other) {\n"
        "    return [other]<class = void>() {\n"
        f"        auto [one, ...{small}{attr}] = Pair{{1, 2}};\n"
        f"        auto [...{large}{attr}, two] = Triple{{3, 4, 5}};\n"
        f"        return int(other ? 2 + sizeof...({packs[second]}) : sizeof...({packs[first]}));\n"
        "    }();\n"
        "}\n"
        "static_assert(__is_same(decltype(compute(false)), int));\n"
        "}\n"
    )


def _control(scope: ControlScope, decl: str, body: str, condition: str) -> str:
    match scope:
        case ControlScope.IF_CONDITION:
            return f"if ({decl}) {{ {body} }} else {{ {body} }}"
        case ControlScope.IF_INIT:
            return f"if ({decl}; {condition}) {{ {body} }} else {{ {body} }}"
        case ControlScope.SWITCH_CONDITION:
            return f"switch ({decl}) {{ case 1: {body} default: {body} }}"
        case ControlScope.SWITCH_INIT:
            return f"switch ({decl}; {condition}) {{ case 1: {body} default: {body} }}"
        case ControlScope.FOR_CONDITION:
            return f"for (; {decl};) {{ {body} }}"
        case ControlScope.FOR_INIT:
            return f"for ({decl}; {condition};) {{ {body} }}"
        case ControlScope.WHILE_CONDITION:
            return f"while ({decl}) {{ {body} }}"
        case ControlScope.RANGE_DECLARATION:
            return f"for ({decl} : rows) {{ {body} }}"
        case ControlScope.RANGE_INIT:
            return f"for ({decl}; auto row : rows) {{ {body} }}"


_CONTROL_BOARD = (
    "struct Board {\n"
    "    int ready, a, b;\n"
    "    constexpr operator int() const { return ready; }\n"
    "};\n"
)
_RANGE_SCOPES = (ControlScope.RANGE_DECLARATION, ControlScope.RANGE_INIT)


def _control_declaration(scope: ControlScope, name: str, attr: str = "") -> str:
    binding = f"auto [ready, ...{name}{attr}]"
    if scope == ControlScope.RANGE_DECLARATION:
        return binding
    return f"{binding} = Board{{1, 2, 3}}"


def control_header(state: State, scope: ControlScope) -> str:
    first, second, form = state
    small, large = ("shorter", "longer") if form & 1 else ("small", "large")
    attr = " [[maybe_unused]]" if form & 2 else ""
    names = (small, large)
    rows = "        Board rows[] = {{1, 2, 3}};\n" if scope in _RANGE_SCOPES else ""

    def branch(selection: int, offset: int) -> str:
        decl = _control_declaration(scope, large, attr)
        body = f"return {offset} + int(sizeof...({names[selection]}));"
        return _control(scope, decl, body, f"sizeof...({large}) == 2")

    return (
        'extern "C" int anchor();\n'
        "namespace fixture {\n"
        f"{_CONTROL_BOARD}"
        "inline auto compute(bool other) {\n"
        "    return [other]<class = void>() {\n"
        f"{rows}"
        f"        auto [one, two, ...{small}{attr}] = Board{{1, 2, 3}};\n"
        f"        if (other) {{ {branch(second, 2)} }}\n"
        f"        {branch(first, 0)}\n"
        "        return -1;\n"
        "    }();\n"
        "}\n"
        "static_assert(__is_same(decltype(compute(false)), int));\n"
        "}\n"
    )


def control_shadow(scope: ControlScope, *, leak: bool) -> str:
    inner = "inner" if leak else "items"
    rows = "    Board rows[] = {{1, 2, 3}};\n" if scope in _RANGE_SCOPES else ""
    # The selected body returns to the enclosing block even for an iteration.
    body = f"inside = sizeof...({inner}); " + (
        "" if scope in (ControlScope.IF_CONDITION, ControlScope.IF_INIT) else "break;"
    )
    statement = _control(
        scope,
        _control_declaration(scope, inner),
        body,
        "true",
    )
    return (
        f"{_CONTROL_BOARD}"
        "template<class = void> constexpr int observe() {\n"
        f"{rows}"
        "    auto [ready, tail, ...items] = Board{1, 2, 3};\n"
        "    int inside = 0;\n"
        f"    {statement}\n"
        f"    return sizeof...({inner}) + inside;\n"
        "}\n"
        "static_assert(observe<>() == 3);\n"
    )


def middle_pack_control(*, index_empty: bool) -> str:
    selection = "empty...[0]" if index_empty else "values...[0] + sizeof...(empty)"
    return (
        "struct Pair { int a; int b; };\n"
        "struct Triple { int a; int b; int c; };\n"
        "template<class = void> constexpr int check() {\n"
        "    auto [left, ...empty, right] = Pair{1, 2};\n"
        "    auto [head, ...values, tail] = Triple{3, 4, 5};\n"
        f"    return {selection};\n"
        "}\n"
        "static_assert(check<>() == 4);\n"
    )
