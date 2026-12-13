# SPDX-License-Identifier: Apache-2.0
"""Recognize C typeof type spellings and consume compiler desugaring."""

from __future__ import annotations

import re

from .fundamental_type import FUNDAMENTAL_KEYWORDS
from .identity_literals import quoted_literal_spans
from .int_spelling import canonical_int_spelling

_OPERATOR = r"(?P<operator>typeof_unqual|__typeof_unqual__|typeof|__typeof__|__typeof)"
_TYPEOF = re.compile(_OPERATOR + r"\s*\(\s*(?P<operand>[A-Za-z_][\w\s]*)\)")
_TYPEOF_PREFIX = re.compile(_OPERATOR + r"\s*\(")
_CV = frozenset({"const", "volatile"})


def builtin_typeof_spelling(spelling: str) -> str | None:
    """Return the scalar type, or leave a dependent or expression operand unknown."""
    if "typeof" not in spelling:
        return None
    match = _TYPEOF.fullmatch(spelling.strip())
    if match is None:
        return None
    tokens = match["operand"].split()
    qualifiers = [token for token in tokens if token in _CV]
    base = [token for token in tokens if token not in _CV]
    if not base or "_BitInt" in base or not FUNDAMENTAL_KEYWORDS.issuperset(base):
        return None
    scalar = canonical_int_spelling(" ".join(base))
    return scalar if "unqual" in match["operator"] else " ".join((*qualifiers, scalar))


def direct_typeof_desugaring(spelling: str, desugared: str) -> str | None:
    """Use Clang's type when the entire spelling is one typeof operator.

    A wrapper such as ``typeof(x) *`` belongs to the declarator. Returning its
    whole canonical type as the inner typeof node would add the wrapper twice
    when the CastXML type graph is rebuilt.
    """
    if not desugared or desugared == spelling or "typeof" not in spelling:
        return None
    text = spelling.strip()
    match = _TYPEOF_PREFIX.match(text)
    if match is None:
        return None
    literals = iter(quoted_literal_spans(text))
    literal = next(literals, None)
    depth = 1
    for index in range(match.end(), len(text)):
        if literal is not None and index >= literal[1]:
            literal = next(literals, None)
        if literal is not None and literal[0] <= index < literal[1]:
            continue
        if text[index] == "(":
            depth += 1
        elif text[index] == ")":
            depth -= 1
            if depth == 0:
                return desugared if index == len(text) - 1 else None
    return None
