"""Stringization and token-paste spellings in a conditional public header."""

from __future__ import annotations

from enum import IntEnum
from itertools import product

HEAD = "preprocessing-operator"
MIN_EDITION = 2020
BASE = "public_entry"
SYMBOL = "api_extra"


class Declaration(IntEnum):
    ABSENT = 0
    WRITTEN = 1
    PASTED = 2


State = tuple[Declaration, bool, int]
STATES = tuple(product(Declaration, (False, True), range(4)))


def semantics(state: State) -> int:
    declaration, exported, _ = state
    return 2 * declaration + exported


def header(state: State) -> str:
    declaration, _, spelling = state
    directive = "%:" if spelling & 1 else "#"
    stringize, paste = ("%:", "%:%:") if spelling & 2 else ("#", "##")
    lines = [
        f"{directive}define STRINGIZE(x) {stringize}x",
        f"{directive}define FIXTURE_TEXT STRINGIZE(marker_token)",
        f'extern "C" int {BASE}();',
        f"{directive}ifdef FEATURE",
    ]
    if declaration is Declaration.WRITTEN:
        lines.append(f'extern "C" int {SYMBOL}();')
    elif declaration is Declaration.PASTED:
        lines.extend(
            (
                f'{directive}define DECL(n) extern "C" int api_ {paste} n();',
                "DECL(extra)",
            )
        )
    return "\n".join((*lines, f"{directive}endif", ""))


def provider(state: State) -> str:
    _, exported, _ = state
    definition = f'extern "C" int {SYMBOL}() {{ return 3; }}\n' if exported else ""
    return f'#include "api.hpp"\nextern "C" int {BASE}() {{ return 0; }}\n' + definition


STRINGIZED_CLIENT = """#include "api.hpp"
constexpr char result[] = FIXTURE_TEXT;
constexpr char expected[] = "marker_token";
static_assert(sizeof(result) == sizeof(expected));
constexpr bool equal() {
    for (unsigned i = 0; i < sizeof(expected); ++i)
        if (result[i] != expected[i]) return false;
    return true;
}
static_assert(equal());
"""

DECLARATION_CLIENT = f'#include "api.hpp"\nauto pointer = &{SYMBOL};\n'
LINK_CLIENT = (
    f'extern "C" int {SYMBOL}();\nint main() {{ return {SYMBOL}() == 3 ? 0 : 1; }}\n'
)
