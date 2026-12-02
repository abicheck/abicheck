"""Independent enum identity, declarator form and elaborated spelling edits."""

from __future__ import annotations

from itertools import product

HEAD = "elaborated-enum-specifier"
EDITION = 2020
SYMBOL = "transport"
NAMESPACES = ("west", "east")
SUFFIXES = ("", " *", " &")
STATES = tuple(product(range(2), range(3), range(4)))
State = tuple[int, int, int]


def semantics(state: State) -> int:
    target, form, _ = state
    return 3 * target + form


def resolved_type(state: State) -> str:
    target, form, _ = state
    return f"enum {NAMESPACES[target]}::Code{SUFFIXES[form]}"


def expected_findings(old: State, new: State) -> list[tuple[str, str, str, str]]:
    before, after = resolved_type(old), resolved_type(new)
    findings = []
    if before != after:
        findings.append(("func_params_changed", SYMBOL, before, after))
    old_depth, new_depth = before.count("*"), after.count("*")
    if old_depth != new_depth:
        findings.append(
            ("param_pointer_level_changed", SYMBOL, str(old_depth), str(new_depth))
        )
    return findings


def parameter(state: State) -> str:
    target, form, spelling = state
    keyword = "enum " if spelling < 2 else ""
    root = "::" if spelling % 2 else ""
    return f"{keyword}{root}{NAMESPACES[target]}::Code{SUFFIXES[form]}"


def header(state: State, *, hidden: bool = False) -> str:
    enums = (
        "namespace west { enum Code : unsigned { good = 1 }; }\n"
        "namespace east { enum Code : unsigned { good = 1 }; }\n"
    )
    hide = "namespace west { inline constexpr int Code = 7; }\n" if hidden else ""
    return enums + hide + f'extern "C" int {SYMBOL}({parameter(state)});\n'


def provider(state: State) -> str:
    return f'#include "api.hpp"\nextern "C" int {SYMBOL}({parameter(state)}) {{ return 0; }}\n'


def client(state: State) -> str:
    return (
        '#include "api.hpp"\n'
        f"static_assert(__is_same(decltype(&{SYMBOL}), int (*)({resolved_type(state)})));\n"
    )
