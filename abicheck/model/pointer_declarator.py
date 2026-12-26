# SPDX-License-Identifier: Apache-2.0
"""Whether a type spelling is itself a pointer."""

from __future__ import annotations

import re

__all__ = ["is_pointer_spelling"]

#: The ``(*`` or ``(C::*`` group a pointer declarator is written in.
_DECLARATOR_GROUP_RE = re.compile(r"\(\s*(?:[\w:]+::)?\s*\*")


def is_pointer_spelling(type_str: str) -> bool:
    """Whether the type's own declarator is a pointer.

    A ``*`` inside a template argument or a parameter list belongs to another
    type: ``conditional<true, int *, X>`` is a class.
    """
    depth = 0
    declarator = type_str.replace("->", "")
    for index, char in enumerate(declarator):
        if char == "<":
            depth += 1
        elif char == ">":
            depth -= 1
        elif char == "(" and not _DECLARATOR_GROUP_RE.match(declarator, index):
            depth += 1
        elif char == ")" and depth:
            depth -= 1
        elif char == "*" and depth == 0:
            return True
    return False
