"""C++20 direct and rewritten use of a defaulted member comparison."""

from __future__ import annotations

HEADS = ("compare-expression", "operator")
MIN_EDITION = 2020
CLIENTS = {
    "stable": "int use() { return anchor(); }",
    "rewritten": "bool use(const api::P& a, const api::P& b) { return a < b; }",
    "direct": "bool use(const api::P& a, const api::P& b) { return (a <=> b) < 0; }",
}
SYMBOLS = {"_ZNK3api1PssERKS0_", "_ZNK3api4LeafssERKS0_"}


def header(callable_: bool, explicit_inline: bool) -> str:
    inline = "inline " if explicit_inline else ""
    body = "{ return n <=> other.n; }" if callable_ else "= delete;"
    return (
        "#include <compare>\n"
        "namespace api {\n"
        f"struct Leaf {{ int n; {inline}constexpr std::strong_ordering "
        f"operator<=>(const Leaf& other) const {body} }};\n"
        "struct P { Leaf n; constexpr std::strong_ordering "
        "operator<=>(const P& other) const = default; };\n"
        "}\n"
        'extern "C" int anchor();\n'
    )


def accepts(callable_: bool, client: str) -> bool:
    return callable_ or client == "stable"
