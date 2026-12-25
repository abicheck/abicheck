# SPDX-License-Identifier: Apache-2.0
"""One spelling for C11's two: ``_Atomic(int)`` is ``_Atomic int``.

Only the parenthesized form can apply ``_Atomic`` to a pointer itself, so
``_Atomic(int *)`` keeps its parentheses: without them it would read as a
pointer to an atomic ``int``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

__all__ = [
    "atomic_spelling",
    "canonical_atomics",
    "is_atomic_spelling",
    "leading_qualifiers",
    "qualified",
    "with_typedefs_expanded",
    "without_atomics",
]

_CALL = re.compile(r"\b_Atomic ?\(([^()]*)\)")
_WORD = re.compile(r"\b_Atomic ?")
_CV = re.compile(r"^((?:const |volatile )*)(.*)$", re.S)
_POINTER = re.compile(r"\*(?: const| volatile)*$")
_REPEATED = re.compile(r"\b(const|volatile)(?: \1\b)+")


def atomic_spelling(element: str) -> str:
    """The atomic version of the type spelled *element*."""
    return f"_Atomic({element})" if "*" in element else f"_Atomic {element}"


def canonical_atomics(spelling: str) -> str:
    """*spelling* with parentheses only where they carry meaning."""
    return _CALL.sub(lambda m: atomic_spelling(m[1].strip()), spelling)


def without_atomics(spelling: str) -> str:
    """*spelling* as a producer with no word for ``_Atomic`` writes it."""
    return _WORD.sub("", _CALL.sub(r"\1", spelling))


def is_atomic_spelling(spelling: str) -> bool:
    """Whether *spelling* is an atomic type, not a pointer to one."""
    if spelling.startswith("_Atomic("):
        return spelling.endswith(")")
    return spelling.startswith("_Atomic ") and not re.search(r"[*\[(]", spelling)


def leading_qualifiers(spelling: str) -> tuple[str, str]:
    """The qualifiers *spelling* begins with, and the rest."""
    found = _CV.match(spelling)
    assert found is not None  # every part is optional
    return found[1], found[2]


def with_typedefs_expanded(spelling: str, targets: Mapping[str, str]) -> str:
    """*spelling* with each unqualified name in *targets* written out once."""
    if not targets:
        return spelling
    names = "|".join(map(re.escape, targets))
    text = re.sub(
        rf"(?<![\w:])(?<!\bconst )(?<!\bvolatile )((?:const |volatile )*)({names})(?![\w:])",
        lambda m: qualified(m[1], targets[m[2]]),
        spelling,
    )
    return _REPEATED.sub(r"\1", text)


def qualified(qualifiers: str, spelling: str) -> str:
    """The type *spelling* with leading *qualifiers*, which on a pointer type
    qualify the pointer and so follow its ``*``."""
    if qualifiers and _POINTER.search(spelling):
        return f"{spelling} {qualifiers.rstrip()}"
    return qualifiers + spelling
