# SPDX-License-Identifier: Apache-2.0
"""Grammar of C and C++ type spellings, shared by the comparers."""

from __future__ import annotations

import re

#: A size annotation, an elaborated keyword, whitespace and a global qualifier.
_ELABORATION = re.compile(
    r"\(\d+ (?:bytes|bits)\)|\b(?:struct|class|union|enum)\b|\s+|(?<![A-Za-z0-9_>])::"
)


def without_elaboration(text: str) -> str:
    """*text* without the parts that carry no type meaning."""
    return _ELABORATION.sub("", text)


def is_scope_tail(name: str, full: str) -> bool:
    """Whether *name* is *full* or its innermost components."""
    return full == name or full.endswith("::" + name)
