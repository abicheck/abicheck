"""Reserved words and identifier spellings that resemble C++ keywords."""

from __future__ import annotations

from itertools import product

HEAD = "keyword"
MIN_EDITION = 2020

# [lex.key], through C++23. N5050 adds contract_assert to this table.
KEYWORDS = tuple(
    """
    alignas alignof asm auto bool break case catch char char16_t char32_t char8_t
    class co_await co_return co_yield concept const const_cast consteval constexpr
    constinit continue decltype default delete do double dynamic_cast else enum
    explicit export extern false float for friend goto if inline int long mutable
    namespace new noexcept nullptr operator private protected public register
    reinterpret_cast requires return short signed sizeof static static_assert
    static_cast struct switch template this thread_local throw true try typedef
    typeid typename union unsigned using virtual void volatile wchar_t while
    """.split()
)
OPERATOR_WORDS = tuple(
    "and and_eq bitand bitor compl not not_eq or or_eq xor xor_eq".split()
)
CONTEXTUAL_NAMES = ("final", "override", "import", "module", "include", "define")
FUNCTIONS = ("final", "include")
SYMBOLS = tuple(f"_Z{len(name)}{name}i" for name in FUNCTIONS)
TYPES = ("int", "double")
State = tuple[bool, bool, int]
STATES = tuple(product((False, True), (False, True), range(4)))


def header(state: State) -> str:
    first, second, spelling = state
    types = TYPES[first], TYPES[second]
    lines = [f"{ret} {name}(int);" for ret, name in zip(types, FUNCTIONS, strict=True)]
    if spelling == 1:
        lines = ["#define ENTRY final", lines[0].replace("final", "ENTRY"), lines[1]]
    elif spelling == 2:
        lines.insert(0, "#include <stddef.h>")
    elif spelling == 3:
        lines = ["/* ordinary identifiers */", *lines, "// override"]
    return "\n".join([*lines, ""])


def provider(state: State, *, names: tuple[str, str] = FUNCTIONS) -> str:
    types = TYPES[state[0]], TYPES[state[1]]
    definitions = [
        f"{ret} {name}(int value) {{ return value; }}"
        for ret, name in zip(types, names, strict=True)
    ]
    return "\n".join(['#include "api.h"', *definitions, ""])


def client(names: tuple[str, str] = FUNCTIONS) -> str:
    first, second = names
    return f"""\
#include "api.h"
#include <type_traits>
int main() {{
    if ({first}(3) != 3 || {second}(7) != 7) return 8;
    return 2 * std::is_same_v<decltype({first}(0)), double>
             + std::is_same_v<decltype({second}(0)), double>;
}}
"""
