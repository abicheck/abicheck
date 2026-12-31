# SPDX-License-Identifier: Apache-2.0
"""Keys of C++ file-scope ``static`` functions, which castxml does not mangle.

Such a function is keyed by its bare name. Two of them can share it: overloads,
or functions of the same name in two namespaces. The symbol index keeps one
record per key, so a change of the other would go unseen. A shared key is
replaced by the scoped signature; a name used once keeps its bare key.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from ....model.declarations import Function
from ....model.header_only_definition import (
    is_internal_free_function,
    qualified_source_name,
)

__all__ = ["separate_shared_static_keys"]


def separate_shared_static_keys(
    functions: list[Function], left_out: Iterable[str] = ()
) -> None:
    """Give each unmangled ``static`` function a key no other record has.

    *left_out* are the keys of functions the header declares and the parse did
    not build: a key must not depend on whether they were built."""
    counts = Counter(fn.mangled for fn in functions)
    counts.update(left_out)
    for fn in functions:
        if (
            counts[fn.mangled] > 1
            and fn.mangled == fn.name
            and not fn.is_extern_c
            and is_internal_free_function(fn)
        ):
            types = ", ".join(param.type for param in fn.params)
            fn.mangled = f"{qualified_source_name(fn)}({types})"
