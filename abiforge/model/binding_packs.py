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


class CaptureMode(StrEnum):
    EMPTY = "empty"
    VALUE_DEFAULT = "value-default"
    REFERENCE_DEFAULT = "reference-default"
    VALUE_PACKS = "value-packs"
    REFERENCE_PACKS = "reference-packs"
    VALUE_INDEX = "value-index"
    REFERENCE_INDEX = "reference-index"
    VALUE_INIT = "value-init"
    REFERENCE_INIT = "reference-init"


INDEX_CAPTURE_MODES = (CaptureMode.VALUE_INDEX, CaptureMode.REFERENCE_INDEX)
INIT_CAPTURE_MODES = (CaptureMode.VALUE_INIT, CaptureMode.REFERENCE_INIT)


def capture_header(state: State, mode: CaptureMode) -> str:
    first, second, form = state
    small, large = ("shorter", "longer") if form & 1 else ("small", "large")
    if mode in INIT_CAPTURE_MODES:
        aliases = ("local_short", "local_long") if form & 2 else ("large", "small")
        ref = "&" if mode == CaptureMode.REFERENCE_INIT else ""
        capture = f"{ref}...{aliases[0]} = {small}, {ref}...{aliases[1]} = {large}"
        return _pack_pair_header(
            small, large, "", _init_capture_body(first, second, aliases, capture)
        )
    attr = " [[maybe_unused]]" if form & 2 else ""
    capture = {
        CaptureMode.EMPTY: "",
        CaptureMode.VALUE_DEFAULT: "=",
        CaptureMode.REFERENCE_DEFAULT: "&",
        CaptureMode.VALUE_PACKS: f"{small}..., {large}...",
        CaptureMode.REFERENCE_PACKS: f"&{small}..., &{large}...",
        CaptureMode.VALUE_INDEX: "=",
        CaptureMode.REFERENCE_INDEX: "&",
    }[mode]
    packs = (small, large)

    def evaluate(selection: int) -> str:
        if mode in INDEX_CAPTURE_MODES:
            expr = f"{large}...[{selection}] + sizeof...({small}) - {small}...[0] - 1"
        else:
            expr = f"sizeof...({packs[selection]})"
        return f"[{capture}] {{ return int({expr}); }}()"

    body = f"        if (other) return 2 + {evaluate(second)};\n        return {evaluate(first)};\n"
    return _pack_pair_header(small, large, attr, body)


def _init_capture_body(
    first: int, second: int, aliases: tuple[str, str], capture: str
) -> str:
    def evaluate(selection: int) -> str:
        selected = aliases[selection]
        expr = f"2 * int(sizeof...({selected})) - {selected}...[0] + 1"
        return f"[{capture}] {{ return {expr}; }}()"

    return f"        if (other) return 2 + {evaluate(second)};\n        return {evaluate(first)};\n"


def _pack_pair_header(small: str, large: str, attr: str, body: str) -> str:
    return (
        'extern "C" int anchor();\n'
        "namespace fixture {\n"
        "struct Pair { int a; int b; };\n"
        "struct Triple { int a; int b; int c; };\n"
        "inline auto compute(bool other) {\n"
        "    return [other]<class = void>() {\n"
        f"        auto [one, ...{small}{attr}] = Pair{{1, 2}};\n"
        f"        auto [...{large}{attr}, two] = Triple{{3, 4, 5}};\n"
        f"{body}"
        "    }();\n"
        "}\n"
        "static_assert(__is_same(decltype(compute(false)), int));\n"
        "}\n"
    )


def capture_shadow(*, evaluate: bool) -> str:
    expression = "items...[0]" if evaluate else "sizeof...(items)"
    return (
        "struct Pair { int a, b; };\n"
        "struct Triple { int a, b, c; };\n"
        "template<class = void> constexpr int observe() {\n"
        "    auto [one, ...items] = Pair{1, 2};\n"
        "    auto [...other, two] = Triple{3, 4, 5};\n"
        "    int captured = [...items = other] { return sizeof...(items); }();\n"
        f"    int outer = [] {{ return {expression}; }}();\n"
        "    int generic = []<class... items> { return sizeof...(items); }();\n"
        "    return captured + outer + generic;\n"
        "}\n"
        "static_assert(observe<>() == 3);\n"
    )


def indexed_capture_control(*, init: bool = False) -> str:
    copy, reference = ("...copies = items", "&...refs = items") if init else ("=", "&")
    copy_pack, ref_pack = ("copies", "refs") if init else ("items", "items")
    return (
        "struct Pair { int a, b; };\n"
        "template<class = void> constexpr int mutate() {\n"
        "    auto [head, ...items] = Pair{1, 2};\n"
        f"    int copy = [{copy}]() mutable {{ return {copy_pack}...[0] += 5; }}();\n"
        f"    int reference = [{reference}] {{ return {ref_pack}...[0] += 1; }}();\n"
        "    return copy * 100 + reference * 10 + items...[0];\n"
        "}\n"
        "static_assert(mutate<>() == 733);\n"
    )


def header(state: State) -> str:
    first, second, form = state
    small, large = ("shorter", "longer") if form & 1 else ("small", "large")
    attr = " [[maybe_unused]]" if form & 2 else ""
    packs = (small, large)
    body = f"        return int(other ? 2 + sizeof...({packs[second]}) : sizeof...({packs[first]}));\n"
    return _pack_pair_header(small, large, attr, body)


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
