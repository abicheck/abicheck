# SPDX-License-Identifier: Apache-2.0
"""Compose a return declarator with a compiler-resolved pack-index type."""

from __future__ import annotations

import re

from ...model.declarator_qualifiers import (
    _split_at_trailing_param_list,
    declarator_sigil_index,
)
from ...model.fundamental_type import is_fundamental_type_spelling

# Match the pointer's own group, leaving the method's trailing cv intact.
_CV = r"(?:const|volatile)"
_CALLABLE_POINTER_TAIL = re.compile(
    rf"\s*(?P<cv>{_CV}(?:\s+{_CV})*)?\s*(?P<bound>\[[0-9]+\])?(?=\)\s*\()"
)


def wrap_pack_index_return(
    target: str | None,
    operator: str,
    qualifiers: tuple[str, ...] = (),
    *,
    extent: int | None = None,
) -> str | None:
    """Spell cv, an array bound, or outer indirection at the callable declarator."""
    if not target:
        return None
    if not (operator or qualifiers or extent is not None):
        return target
    if (
        extent is None
        and not qualifiers
        and is_fundamental_type_spelling(target)
        and not any(char in target for char in "*&()[]")
    ):
        return f"{target} {operator}"
    # Find the first top-level group. A pointer inside a template argument
    # or parameter belongs to a different type.
    if split := _split_at_trailing_param_list(target):
        base, declarator = split
        sigil = declarator_sigil_index(declarator, 1)
        if (
            base
            and sigil is not None
            and declarator[sigil] == "*"
            and (pointer := _CALLABLE_POINTER_TAIL.match(declarator, sigil + 1))
        ):
            cv = set((pointer["cv"] or "").split()).union(qualifiers)
            inner = " ".join(q for q in ("const", "volatile") if q in cv)
            bound = pointer["bound"] or ""
            if extent is not None:
                if bound or extent <= 0:
                    return None
                bound = f"[{extent}]"
            if bound and operator:
                operator = f"({operator})"
            outer = f" {operator}" if inner and operator else operator
            return (
                base
                + declarator[: sigil + 1]
                + inner
                + outer
                + bound
                + declarator[pointer.end() :]
            )
    return None
