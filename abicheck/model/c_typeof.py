# SPDX-License-Identifier: Apache-2.0
"""Desugaring for C typeof operators with a spelled scalar type operand."""

from __future__ import annotations

import re

from .fundamental_type import FUNDAMENTAL_KEYWORDS
from .int_spelling import canonical_int_spelling

_TYPEOF = re.compile(
    r"(?P<operator>typeof_unqual|__typeof_unqual__|typeof|__typeof__|__typeof)"
    r"\s*\(\s*(?P<operand>[A-Za-z_][\w\s]*)\)"
)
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
