"""GNU line-marker witness for the conditionally supported C++ directive."""

from __future__ import annotations

GRAMMAR_HEAD = "conditionally-supported-directive"
MIN_EDITION = 2017
LINES = (100, 200)
FILES = ("published-a.hpp", "published-b.hpp")


def header(line: int, filename: str, *, standard_spelling: bool) -> str:
    directive = "#line" if standard_spelling else "#"
    return (
        "#pragma once\n"
        f'{directive} {line} "{filename}"\n'
        "namespace api { inline constexpr int number = __LINE__; "
        "inline constexpr const char* filename = __FILE__; }\n"
        "namespace control { inline constexpr int number = 17; "
        'inline constexpr const char* filename = "control.hpp"; }\n'
        'extern "C" int anchor();\n'
    )
