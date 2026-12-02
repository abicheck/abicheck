"""A bounded C++26 pack-index rule on Linux x86-64."""

from __future__ import annotations

GRAMMAR_HEAD = "pack-index-specifier"
EDITION = "c++26"
SHAPES = {
    "value": "{type}",
    "pointer": "{type}*",
    "array_reference": "{type} (&)[2]",
    "callback": "void (*)({type})",
}
ELEMENTS = ("int", "long")
CONTROL_SYMBOL = "control_callback"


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
