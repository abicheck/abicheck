"""Defaulted ordering and equality can fail independently."""

from __future__ import annotations

from itertools import product

Release = tuple[bool, bool]
Variant = tuple[Release, bool]
Row = tuple[Variant, Variant, bool, bool]
STATES = tuple(product((False, True), repeat=2))
VARIANTS = tuple(product(STATES, (False, True)))
MEMBER_SYMBOLS = ("_ZNK3api1PssERKS0_", "_ZNK3api1PeqERKS0_")
HIDDEN_FRIEND_SYMBOLS = ("_ZN3apissERKNS_1PES2_", "_ZN3apieqERKNS_1PES2_")
SUBOBJECT_SYMBOLS = ("_ZNK3api4LeafssERKS0_", "_ZNK3api4LeafeqERKS0_")
CLIENTS = {
    (False, False): "(a.operator<=>(b)) < 0",
    (False, True): "a < b",
    (True, False): "a.operator==(b)",
    (True, True): "a != b",
}
HIDDEN_FRIEND_CLIENTS = {
    **CLIENTS,
    (False, False): "operator<=>(a, b) < 0",
    (True, False): "operator==(a, b)",
}


def header(
    state: Release,
    *,
    explicit_equality: bool = False,
    manual_ordering: bool = False,
    hidden_friends: bool = False,
) -> str:
    ordering, equality = state
    order_body = "{ return n <=> other.n; }" if ordering else "= delete;"
    equality_body = "{ return n == other.n; }" if equality else "= delete;"
    ordering_parameter = (
        "const P& lhs, const P& rhs" if hidden_friends else "const P& other"
    )
    equality_parameter = "const P&, const P&" if hidden_friends else "const P&"
    values = "lhs.n.n <=> rhs.n.n" if hidden_friends else "n.n <=> other.n.n"
    definition = f"{{ return {values}; }}" if manual_ordering else "= default;"
    prefix, suffix = ("friend ", "") if hidden_friends else ("", " const")
    explicit = (
        f" {prefix}constexpr bool operator==({equality_parameter}){suffix} = default;"
        if explicit_equality
        else ""
    )
    return (
        "#include <compare>\n"
        "namespace api {\n"
        "struct Leaf { int n;\n"
        f"  constexpr std::strong_ordering operator<=>(const Leaf& other) const {order_body}\n"
        f"  constexpr bool operator==(const Leaf& other) const {equality_body}\n"
        "};\n"
        "struct P { Leaf n;\n"
        f"  {prefix}constexpr std::strong_ordering operator<=>({ordering_parameter}){suffix} {definition}{explicit}\n"
        "};\n"
        "}\n"
        'extern "C" int anchor();\n'
    )
