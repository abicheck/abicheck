"""A bounded C++26 pack-index rule on Linux x86-64."""

from __future__ import annotations

GRAMMAR_HEAD = "pack-index-specifier"
EXPRESSION_GRAMMAR_HEAD = "pack-index-expression"
EDITION = "c++26"
SHAPES = {
    "value": "{type}",
    "pointer": "{type}*",
    "array_reference": "{type} (&)[2]",
    "callback": "void (*)({type})",
}
ELEMENTS = ("int", "long")
CONTROL_SYMBOL = "control_callback"
EXPRESSION_VALUES = {"distinct": (7, 11), "repeated": (17, 17)}


def expression_header(index: int, spelling: int) -> str:
    expr = (str(index), f"0 + {index}")[spelling]
    variables = [
        f"inline constexpr int {name} = pick({first}, {second});"
        for name, (first, second) in EXPRESSION_VALUES.items()
    ]
    return "\n".join(
        [
            "namespace fixture {",
            f"template<class... T> consteval int pick(T... args) {{ return args...[{expr}]; }}",
            *variables,
            "}",
            "namespace control {",
            "template<class... T> consteval int pick(T... args) { return args...[0] + 1; }",
            "inline constexpr int distinct = pick(7, 11);",
            "template<class... T> consteval int with_prefix(int, T... args) { return args...[0]; }",
            "inline constexpr int prefixed = with_prefix(42, 7, 11);",
            "}",
            'extern "C" int anchor();',
            "",
        ]
    )


def header(index: int, spelling: int) -> str:
    expr = (str(index), f"0 + {index}")[spelling]
    declarations = [
        f'extern "C" void probe_{shape}({parameter.format(type="fixture::Selected")});'
        for shape, parameter in SHAPES.items()
    ]
    return "\n".join(
        [
            "namespace fixture {",
            f"template<class... T> using Pick = T...[{expr}];",
            "using Selected = Pick<int, long>;",
            "}",
            "namespace control {",
            "template<class... T> using Pick = T...[0];",
            "using Selected = Pick<short, char>;",
            "}",
            *declarations,
            f'extern "C" void {CONTROL_SYMBOL}(int, void (*)(control::Selected));',
            "",
        ]
    )
