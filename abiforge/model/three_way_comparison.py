"""C++20 direct and rewritten use of a defaulted member comparison."""

from __future__ import annotations

HEADS = ("compare-expression", "operator")
MIN_EDITION = 2020
CLIENTS = {
    "stable": "int use() { return anchor(); }",
    "rewritten": "bool use(const api::P& a, const api::P& b) { return a < b; }",
    "direct": "bool use(const api::P& a, const api::P& b) { return (a <=> b) < 0; }",
}
DEFAULTED_SYMBOL = "_ZNK3api1PssERKS0_"
SYMBOLS = {DEFAULTED_SYMBOL, "_ZNK3api4LeafssERKS0_"}


def header(
    callable_: bool, explicit_inline: bool, *, omit_comparison: bool = False
) -> str:
    inline = "inline " if explicit_inline else ""
    body = "{ return n <=> other.n; }" if callable_ else "= delete;"
    comparison = (
        ""
        if omit_comparison
        else " constexpr std::strong_ordering operator<=>(const P& other) const = default;"
    )
    return (
        "#include <compare>\n"
        "namespace api {\n"
        f"struct Leaf {{ int n; {inline}constexpr std::strong_ordering "
        f"operator<=>(const Leaf& other) const {body} }};\n"
        f"struct P {{ Leaf n;{comparison} }};\n"
        "}\n"
        'extern "C" int anchor();\n'
    )


def accepts(callable_: bool, client: str) -> bool:
    return callable_ or client == "stable"
