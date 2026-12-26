# SPDX-License-Identifier: Apache-2.0
"""Whether a header can put code into its consumers.

CastXML does not record function bodies, and it does not mark a function whose
first declaration is not ``inline``. The Clang join reads the bodies. This test
decides, from the header text and the initializers in the XML, that there is
none to read, so the inline-reach fact is known and empty.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from xml.etree.ElementTree import Element

#: A comment, or a literal that can hold the start of one.
_COMMENT = re.compile(
    rb"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])+'""", re.DOTALL
)
#: A parameter list with a body behind its qualifiers, member initializers or
#: trailing return type, or a macro that opens one. It also matches a statement;
#: that only costs a parse.
_BODY = re.compile(
    rb"\)[^;{}]*(?:\{|<%)|^[ \t]*#[ \t]*define\b(?:\\\r?\n|[^\n])*?(?:\{|<%)",
    re.MULTILINE,
)
_NAME = re.compile(r"[A-Za-z_]\w*")
_CONSTANTS = frozenset({"true", "false", "nullptr", "NULL"})
_NUMERIC_LITERAL_INIT = re.compile(
    r"[+-]?(?:[0-9]|\.[0-9])\S*(?:_[A-Za-z_][A-Za-z_0-9]*|[.eEpP][0-9][0-9A-Za-z]*)"
)
#: The attribute that holds each element's initializer or default argument.
_VALUES = {"Argument": "default", "Field": "init", "Variable": "init"}


def has_header_code(
    root: Element, headers: Iterable[Path], local_ids: set[str | None]
) -> bool:
    """Whether the library's headers hold a body or a computed initializer, or a
    class with private member functions: the Clang join decides who can call them
    (``private_access``)."""
    if any(
        element.get("access") == "private" and element.get("file") in local_ids
        for element in root.iter("Method")
    ):
        return True
    for header in headers:
        try:
            text = Path(header).read_bytes()
        except OSError:
            return True
        if _BODY.search(_COMMENT.sub(b" ", text)):
            return True
    return any(
        name not in _CONSTANTS
        for element in root
        if element.get("file") in local_ids
        for part in (element, *element)
        for name in _NAME.findall(part.get(_VALUES.get(part.tag, ""), ""))
    )


def spells_literal_variable(root: Element, local_ids: set[str | None]) -> bool:
    """Whether a library variable is initialized from a string, a user-defined
    or a fractional literal, whose value CastXML does not resolve."""
    return any(
        el.get("file") in local_ids
        and (
            (init := el.get("init") or "").startswith('"')
            or _NUMERIC_LITERAL_INIT.fullmatch(init)
        )
        for el in root.iter("Variable")
    )
