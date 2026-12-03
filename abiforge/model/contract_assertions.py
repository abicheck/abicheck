"""Independent precondition, postcondition and assertion instantiations."""

from __future__ import annotations

from itertools import product

HEADS = (
    "assertion-statement",
    "attributed-identifier",
    "function-contract-specifier",
    "function-contract-specifier-seq",
    "postcondition-specifier",
    "precondition-specifier",
    "result-name-introducer",
)
MIN_EDITION = 2026
State = tuple[bool, bool, bool, int]
STATES = tuple(product((False, True), (False, True), (False, True), range(4)))
PROBES = tuple(
    (
        name,
        f"struct Candidate {{ bool allowed = true; }};\n"
        f"bool invoke() {{ return {name}(Candidate{{}}).allowed; }}\n",
    )
    for name in ("before_call", "after_call", "in_body")
)


def header(state: State) -> str:
    pre, post, assertion, form = state
    param, result = ("argument", "value") if form == 1 else ("n", "r")

    def condition(object_name: str, rejected: bool) -> str:
        field = "unavailable" if rejected else "allowed"
        if form == 3:
            return f"CHECK({object_name}, {field})"
        spelling = f"{object_name}.{field}"
        return f"({spelling})" if form == 2 else spelling

    def function(name: str, a: bool, b: bool, c: bool) -> str:
        return (
            f"template<class T> constexpr T {name}(T {param})\n"
            f"    pre({condition(param, a)}) post({result}: {condition(result, b)}) {{\n"
            f"    contract_assert({condition(param, c)}); return {param};\n"
            "}\n"
        )

    macros = "#define CHECK(object, field) object.field\n" if form == 3 else ""
    return (
        macros
        + function("before_call", pre, False, False)
        + function("after_call", False, post, False)
        + function("in_body", False, False, assertion)
    )
