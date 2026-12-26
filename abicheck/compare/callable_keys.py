# SPDX-License-Identifier: Apache-2.0
"""The key that the overloads of one function share."""

from __future__ import annotations

from ..diff_cxx_rules import itanium_qualified_name
from ..model.declarations import Function
from ..model.execution_cache import memoized
from ..model.synthetic_key import synthetic_ctor_owner

__all__ = ["CTOR_LEAF", "callable_key"]

#: The last component of a constructor's key.
CTOR_LEAF = "{ctor}"


def callable_key(f: Function) -> str | None:
    """Scope-qualified identity of *f*'s overload set (``ns::C::{ctor}`` for a
    constructor, synthetic header-only keys included); ``None`` for a C name."""
    return _callable_key(f.mangled)


@memoized(maxsize=16384)
def _callable_key(mangled: str) -> str | None:
    owner = synthetic_ctor_owner(mangled)
    if owner is not None:
        return f"{owner}::{CTOR_LEAF}"
    return itanium_qualified_name(mangled)
