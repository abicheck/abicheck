# SPDX-License-Identifier: Apache-2.0
"""One spelling for C11's two: ``_Atomic(int)`` is ``_Atomic int``.

Only the parenthesized form can apply ``_Atomic`` to a pointer itself, so
``_Atomic(int *)`` keeps its parentheses: without them it would read as a
pointer to an atomic ``int``.
"""

from __future__ import annotations

import re

__all__ = ["atomic_spelling", "canonical_atomics", "without_atomics"]

_CALL = re.compile(r"\b_Atomic ?\(([^()]*)\)")
_WORD = re.compile(r"\b_Atomic ?")


def atomic_spelling(element: str) -> str:
    """The atomic version of the type spelled *element*."""
    return f"_Atomic({element})" if "*" in element else f"_Atomic {element}"


def canonical_atomics(spelling: str) -> str:
    """*spelling* with parentheses only where they carry meaning."""
    return _CALL.sub(lambda m: atomic_spelling(m[1].strip()), spelling)


def without_atomics(spelling: str) -> str:
    """*spelling* as a producer with no word for ``_Atomic`` writes it."""
    return _WORD.sub("", _CALL.sub(r"\1", spelling))
