# SPDX-License-Identifier: Apache-2.0
"""Compose one outer indirection with a compiler-resolved pack-index type."""

from __future__ import annotations

import re

from ...model.declarator_qualifiers import _split_at_trailing_param_list
from ...model.fundamental_type import is_fundamental_type_spelling

# Match the outer group of a plain function or member function pointer.
_CALLABLE_POINTER = re.compile(r"\((?:(?:::)?(?:[A-Za-z_]\w*::)+)?\*(?=\)\s*\()")


def wrap_pack_index_return(target: str | None, operator: str) -> str | None:
    """Spell one pointer or reference layer over a scalar or callable pointer."""
    if not target:
        return None
    if is_fundamental_type_spelling(target) and not any(
        char in target for char in "*&()[]"
    ):
        return f"{target} {operator}"
    # Find the first top-level group. A pointer inside a template argument
    # or parameter belongs to a different type.
    if split := _split_at_trailing_param_list(target):
        base, declarator = split
        if base and (pointer := _CALLABLE_POINTER.match(declarator)):
            insertion = len(base) + pointer.end()
            return target[:insertion] + operator + target[insertion:]
    return None
