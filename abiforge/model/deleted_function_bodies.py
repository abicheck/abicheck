"""Two independent header call abilities and four deleted-body spellings."""

from __future__ import annotations

from itertools import product

HEADS = ("deleted-function-body", "plain-string-literal", "unevaluated-string")
MIN_EDITION = 2026
State = tuple[bool, bool, int]
STATES = tuple(product((False, True), (False, True), range(4)))
SYMBOLS = ("_ZN7fixture5firstEv", "_ZNK7fixture5Value6secondEv")
CALLS = ("fixture::first()", "fixture::Value{}.second()")
MESSAGES = ("", "forge ordinary", "forge raw", "forge escape λ\t")
_DELETIONS = (
    "= delete;",
    '= delete("forge ordinary");',
    '= delete(R"(forge raw)");',
    r'= delete("forge escape \u03bb\t");',
)


def header(state: State) -> str:
    first, second, spelling = state
    deleted = _DELETIONS[spelling]
    body_a = "{ return 3; }" if first else deleted
    body_b = "{ return 7; }" if second else deleted
    return (
        'extern "C" int anchor();\n'
        "namespace fixture {\n"
        f"inline int first() {body_a}\n"
        f"struct Value {{ int second() const {body_b} }};\n"
        "}\n"
    )
