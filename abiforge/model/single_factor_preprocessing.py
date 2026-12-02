"""Preprocessor, attribute and assembly witnesses."""

from dataclasses import replace

from .conditional_branches import CONDITIONAL_HEADERS
from .single_factor_edits import HeaderEdit

# The client is compiled after including the public header. Keep macro uses
# in the client so the before/after pair observes the consumer's expansion.
_PREPROCESSOR_EDITS = (
    (
        "replacement-list",
        "#define API(x) ((x)+1)",
        "#define API(x) ((x)-1)",
        "API(4)==5",
    ),
    ("identifier-list", "#define API(x,y) x", "#define API(x) x", "API(3,4)==3"),
    ("lparen", "#define API(x) (x)", "#define API (x) (x)", "API(2)==2"),
    ("pp-number", "#define API 1e2", "#define API 1e3", "API==100"),
    (
        "pp-tokens",
        "#define STR(x) #x\n#define API STR(a b)",
        "#define STR(x) #x\n#define API STR(ab)",
        "sizeof(API)==4",
    ),
    (
        "preprocessing-token",
        "#define JOIN(a,b) a ## b\n#define API JOIN(1,2)",
        "#define JOIN(a,b) a ## b\n#define API JOIN(1,U)",
        "API==12",
    ),
    (
        "new-line",
        "#define API(x) #x\n;",
        "#define API(x) #x ;\n",
        "sizeof(API(test))==5",
    ),
    (
        "if-section",
        "#if 1\n#define API 3\n#else\n#define API 7\n#endif",
        "#if 0\n#define API 3\n#else\n#define API 7\n#endif",
        "API==3",
    ),
    (
        "elif-groups",
        "#if 0\n#elif 1\n#define API 2\n#elif 1\n#define API 3\n#endif",
        "#if 0\n#elif 0\n#define API 2\n#elif 1\n#define API 3\n#endif",
        "API==2",
    ),
    ("group", "#define API 3\n#undef API\n#define API 4", "#define API 3", "API==4"),
    ("group-part", "#define API 5", "#define API 5\n#undef API", "API==5"),
    (
        "text-line",
        "#define DECL constexpr int value=2;\nDECL",
        "#define DECL constexpr int value=2;\n",
        "value==2",
    ),
)

HEADERS = tuple(
    HeaderEdit(
        f"preprocessor-{head}",
        head,
        before,
        after,
        f'static_assert({check}, "public expansion");',
    )
    for head, before, after, check in _PREPROCESSOR_EDITS
) + (
    HeaderEdit(
        "public-header-name",
        "header-name",
        '#include "api_bits.hpp"',
        '#include "api_float.hpp"',
        'static_assert(api_bits>=8,"bits");',
        include_files=(
            ("api_bits.hpp", "#pragma once\nconstexpr int api_bits = 8;\n"),
            ("api_float.hpp", "#pragma once\n"),
        ),
    ),
)


# These primary IDs are present in N3337 and N4140 but absent in N4659.
# This cohort measures the contiguous C++11/14 interval.
_EARLY_DIRECTIVES = (
    (
        "control-line",
        "#define API 1\n#undef API",
        "#define API 1",
        "#ifdef API\n#error API must be undefined\n#endif",
        False,
    ),
    (
        "if-group",
        "#ifndef API\n#define API 2\n#endif",
        "#ifdef API\n#define API 2\n#endif",
        'static_assert(API==2,"value");',
        False,
    ),
    (
        "elif-group",
        "#if 0\n#elif 3>2\n#define API 4\n#endif",
        "#if 0\n#elif 3<2\n#define API 4\n#endif",
        'static_assert(API==4,"value");',
        False,
    ),
    (
        "else-group",
        "#if 0\n#else\nstruct Public {};\n#endif",
        "#if 0\n#else\nstruct Private {};\n#endif",
        "Public item;",
        False,
    ),
    (
        "endif-line",
        "#if 0\n#endif\nstruct Public {};",
        "#if 0\nstruct Public {};\n#endif",
        "Public item;",
        False,
    ),
    (
        "preprocessing-op-or-punc",
        "#define API(a,b) a ## b",
        "#define API(a,b) a + b",
        'static_assert(API(1,2)==12,"paste");',
        False,
    ),
    (
        "non-directive",
        "#if 0\n# not_a_directive\n#endif\nstruct S {};",
        "#if 0\n# another_non_directive\n#endif\nstruct S {};",
        "S item;",
        True,
    ),
)

HEADERS += tuple(
    HeaderEdit(
        f"preprocessor-{head}",
        head,
        before,
        after,
        client,
        compatible=compatible,
        through=2014,
    )
    for head, before, after, client, compatible in _EARLY_DIRECTIVES
) + (
    HeaderEdit(
        "remove-header-guard",
        "preprocessing-file",
        "#ifndef PUBLIC_HPP\n#define PUBLIC_HPP\nstruct S {};\n#endif",
        "struct S {};",
        '#include "api.hpp"\nS item;',
    ),
)

# These production names return in N4861. Replay the existing examples at the
# later editions too. The elif example has its own matrix and C++23 spelling.
HEADERS += (
    tuple(
        replace(edit, name=f"{edit.name}-modern", since=2020, through=None)
        for edit in HEADERS
        if edit.through == 2014 and edit.grammar not in {"elif-group", "non-directive"}
    )
    + CONDITIONAL_HEADERS
)


# Both releases see exactly the same include tree. Only the header-name
# spelling changes, including single-character edits for h-char and q-char.
_INCLUDE_EDITS = (
    ("h-char", "<api1.h>", "<api2.h>"),
    ("h-char-sequence", "<left.h>", "<right.h>"),
    ("q-char", '"api1.h"', '"api2.h"'),
    ("q-char-sequence", '"left.h"', '"right.h"'),
)
HEADERS += tuple(
    HeaderEdit(
        f"include-{head}",
        head,
        f"#include {old}",
        f"#include {new}",
        'static_assert(value==1,"selected header");',
        include_files=(
            (old[1:-1], "constexpr int value=1;\n"),
            (new[1:-1], "constexpr int value=2;\n"),
        ),
    )
    for head, old, new in _INCLUDE_EDITS
)

_MODERN_EDITS = (
    (
        HeaderEdit(
            "preprocessor-header-name-tokens",
            "header-name-tokens",
            '#define TARGET "one.hpp"\n#include TARGET',
            '#define TARGET "two.hpp"\n#include TARGET',
            'static_assert(value == 1, "first header");',
            since=2020,
            include_files=(
                ("one.hpp", "inline constexpr int value = 1;"),
                ("two.hpp", "inline constexpr int value = 2;"),
            ),
        ),
        'static_assert(value == 2, "second header");',
    ),
    (
        HeaderEdit(
            "preprocessor-has-attribute",
            "has-attribute-expression",
            "#if __has_cpp_attribute(nodiscard)\nusing Selected = int;\n#else\nusing Selected = long;\n#endif",
            "#if __has_cpp_attribute(abiforge::unregistered_spelling)\nusing Selected = int;\n#else\nusing Selected = long;\n#endif",
            'static_assert(__is_same(Selected, int), "supported attribute");',
            since=2020,
        ),
        'static_assert(__is_same(Selected, long), "unknown attribute");',
    ),
    (
        HeaderEdit(
            "preprocessor-va-opt",
            "va-opt-replacement",
            "#define API(...) (0 __VA_OPT__(+ (__VA_ARGS__)))",
            "#define API(...) (0 __VA_OPT__(- (__VA_ARGS__)))",
            'static_assert(API(3) == 3, "nonempty tail");',
            since=2020,
        ),
        'static_assert(API() == 0, "empty tail");',
    ),
)

MODERN_PREPROCESSOR_HEADERS = tuple(edit for edit, _ in _MODERN_EDITS)
MODERN_PREPROCESSOR_CLIENTS = {edit.name: client for edit, client in _MODERN_EDITS}
MONOTONE_PREPROCESSOR_EDITS = frozenset({"preprocessor-va-opt"})
