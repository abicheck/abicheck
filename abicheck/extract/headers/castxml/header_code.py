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

_COMMENT = re.compile(rb"//[^\n]*|/\*.*?\*/", re.DOTALL)
#: A parameter list with a body behind its qualifiers, member initializers or
#: trailing return type. It also matches a statement or a macro; that only costs
#: a parse.
_BODY = re.compile(rb"\)[^;{}]*\{")
_NAME = re.compile(r"[A-Za-z_]\w*")
_CONSTANTS = frozenset({"true", "false", "nullptr", "NULL"})
#: The attribute that holds each element's initializer or default argument.
_VALUES = {"Argument": "default", "Field": "init", "Variable": "init"}


def has_header_code(
    root: Element, headers: Iterable[Path], local_ids: set[str | None]
) -> bool:
    """Whether the library's headers hold a body or a computed initializer."""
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
