"""A defaulted comparison whose ordering and generated equality can fail independently."""

from __future__ import annotations

from itertools import product

Release = tuple[bool, bool]
Row = tuple[Release, Release, bool, bool]
STATES = tuple(product((False, True), repeat=2))
MEMBER_SYMBOLS = ("_ZNK3api1PssERKS0_", "_ZNK3api1PeqERKS0_")
SUBOBJECT_SYMBOLS = ("_ZNK3api4LeafssERKS0_", "_ZNK3api4LeafeqERKS0_")
CLIENTS = {
    (False, False): "(a.operator<=>(b)) < 0",
    (False, True): "a < b",
    (True, False): "a.operator==(b)",
    (True, True): "a != b",
}


def header(state: Release, *, explicit_equality: bool = False) -> str:
    ordering, equality = state
    order_body = "{ return n <=> other.n; }" if ordering else "= delete;"
    equality_body = "{ return n == other.n; }" if equality else "= delete;"
    explicit = (
        " constexpr bool operator==(const P&) const = default;"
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
        f"  constexpr std::strong_ordering operator<=>(const P&) const = default;{explicit}\n"
        "};\n"
        "}\n"
        'extern "C" int anchor();\n'
    )
