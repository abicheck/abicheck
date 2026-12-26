# SPDX-License-Identifier: Apache-2.0
"""Recognition of arrays in C type spellings."""

from __future__ import annotations

import re

from .execution_cache import memoized

_FAM_TYPE_RE = re.compile(
    r"^(?P<base>.+?)(?P<bound>\[\s*0?\s*\])(?:\s*\[\s*\d+\s*\])*$"
)
_GROUPED_POINTER_RE = re.compile(r"\(\s*[*&][^()]*\)\s*$")
_ARRAY_OF_POINTERS_RE = re.compile(
    r"^[^(\[\]]+\(\s*(?:\*\s*(?:(?:const|volatile|restrict)\b\s*)*)+"
    r"(?P<bound>\[\s*0?\s*\])(?:\s*\[\s*\d+\s*\])*\s*\)\s*(?:\(|\[)"
)
_FIXED_ARRAY_RE = re.compile(
    r"(?P<element>[^()\[\]]*[^()\[\]\s])\s*\[\s*(?P<count>\d+)\s*\]"
)


def fixed_array(spelling: str) -> tuple[str, int] | None:
    """``(element, count)`` of a one-dimensional array of known bound."""
    match = _FIXED_ARRAY_RE.fullmatch(spelling)
    return (match["element"], int(match["count"])) if match is not None else None


@memoized(maxsize=4096)
def is_flexible_array_member(spelling: str) -> bool:
    """Recognize an incomplete outer array dimension, including GNU zero size."""
    return _flexible_array_match(spelling) is not None


@memoized(maxsize=4096)
def _flexible_array_match(spelling: str) -> re.Match[str] | None:
    match = _FAM_TYPE_RE.fullmatch(spelling)
    if (
        match
        and "[" not in match["base"]
        and not _GROUPED_POINTER_RE.search(match["base"])
    ):
        return match
    # A C array of callbacks has its outer bound inside the pointer
    # declarator, as in int (*[])(int) or int (*[0])(int).
    return _ARRAY_OF_POINTERS_RE.match(spelling)


def flexible_array_element_spelling(spelling: str) -> str | None:
    match = _flexible_array_match(spelling)
    if match is None:
        return None
    start, end = match.span("bound")
    return spelling[:start].rstrip() + spelling[end:]


def with_incomplete_bound(spelling: str) -> str:
    """*spelling* with a zero outer bound written as an incomplete one.

    ``T[0]`` (GNU) and ``T[]`` (C99) are one flexible array: neither takes
    storage in its record, and both are indexed with the stride of ``T``.
    """
    match = _flexible_array_match(spelling)
    if match is None:
        return spelling
    start, end = match.span("bound")
    return f"{spelling[:start].rstrip()}[]{spelling[end:]}"
