# SPDX-License-Identifier: Apache-2.0
"""Compose a return declarator with a compiler-resolved pack-index type."""

from __future__ import annotations

import re

from ...model.declarator_qualifiers import _split_at_trailing_param_list
from ...model.fundamental_type import is_fundamental_type_spelling

# Match the pointer's own group, leaving the method's trailing cv intact.
_CV = r"(?:const|volatile)"
_CALLABLE_POINTER = re.compile(
    rf"(?P<pointer>\((?:(?:::)?(?:[A-Za-z_]\w*::)+)?\*)"
    rf"\s*(?P<cv>{_CV}(?:\s+{_CV})*)?\s*(?=\)\s*\()"
)


def wrap_pack_index_return(
    target: str | None, operator: str, qualifiers: tuple[str, ...] = ()
) -> str | None:
    """Apply pointer-level cv and one outer indirection to a selected callable."""
    if not target:
        return None
    if not (operator or qualifiers):
        return target
    if (
        not qualifiers
        and is_fundamental_type_spelling(target)
        and not any(char in target for char in "*&()[]")
    ):
        return f"{target} {operator}"
    # Find the first top-level group. A pointer inside a template argument
    # or parameter belongs to a different type.
    if split := _split_at_trailing_param_list(target):
        base, declarator = split
        if base and (pointer := _CALLABLE_POINTER.match(declarator)):
            cv = set((pointer["cv"] or "").split()).union(qualifiers)
            inner = " ".join(q for q in ("const", "volatile") if q in cv)
            outer = f" {operator}" if inner and operator else operator
            return (
                base + pointer["pointer"] + inner + outer + declarator[pointer.end() :]
            )
    return None
