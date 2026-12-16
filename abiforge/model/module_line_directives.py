"""Standard line directives before a named C++26 module interface."""

from __future__ import annotations

from .module_exports import State, interface as export_interface

HEADS = ("line-directive", "line-directives")
MIN_EDITION = 2026

_PREAMBLES = (
    ("", None, None),
    ("#line 100\n", 101, None),
    ('#line 100 "presumed-one.hpp"\n#line 200\n', 201, "presumed-one.hpp"),
    (
        '/* source map */ # /* pivot */ line 100 "presumed-two.cppm"\n'
        "#line 300 // retain the file name\n"
        "module;\n#line 400\n",
        401,
        "presumed-two.cppm",
    ),
)


def interface(state: State, *, include_location_assertions: bool = True) -> str:
    first, second, form = state
    preamble, line, filename = _PREAMBLES[form]
    # Hold the function source fixed and vary the line-control preamble.
    declaration, _, functions = export_interface((first, second, 0)).partition("\n")
    if not include_location_assertions:
        return preamble + declaration + "\n" + functions
    assertions = []
    if line is not None:
        assertions.append(f"static_assert(__LINE__ == {line});\n")
    if filename is not None:
        assertions.append(
            f'static_assert(__builtin_strcmp(__FILE__, "{filename}") == 0);\n'
        )
    return preamble + declaration + "\n" + "".join(assertions) + functions
