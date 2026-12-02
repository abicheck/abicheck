"""Named Unicode escapes in a character constant and a template default."""

from __future__ import annotations

HEADS = ("n-char", "n-char-sequence", "named-universal-character")
MIN_EDITION = 2023
FORMS = 4
SPELLINGS = ("named", "numeric", "direct")
CHARS = ("α", "β")
NAMES = ("GREEK SMALL LETTER ALPHA", "GREEK SMALL LETTER BETA")
State = tuple[int, str, str]


def spelling(index: int, form: str) -> str:
    if form == "named":
        return rf"\N{{{NAMES[index]}}}"
    if form == "numeric":
        return rf"\u{ord(CHARS[index]):04X}"
    return CHARS[index]


def header(state: State) -> str:
    meaning, character_spelling, template_spelling = state
    value = spelling(meaning % 2, character_spelling)
    target = spelling(meaning // 2, template_spelling)
    return f"""extern "C" int anchor();
namespace api {{
template<class> struct α {{}};
template<class> struct β {{}};
inline constexpr char32_t marker = U'{value}';
template<template<class> class Target = api::{target}> struct Choice {{
    using selected = Target<void>;
}};
}}
"""


def client(meaning: int) -> str:
    value, target = CHARS[meaning % 2], CHARS[meaning // 2]
    return (
        f"static_assert(api::marker == U'{value}', \"character value\");\n"
        f'static_assert(__is_same(api::Choice<>::selected, api::{target}<void>), "target identity");\n'
    )
