# SPDX-License-Identifier: Apache-2.0
"""One resolved spelling for ordinary GNU vectors in callback types."""

from __future__ import annotations

from ...model.resolved_type import RType, Unresolved, arithmetic, leaf, render


def vector_slot(element: str, lanes: int) -> RType:
    """Keep the element and lane count without guessing target sizeof(long)."""
    base = arithmetic(element)
    if base is None or type(lanes) is not int or lanes <= 0:
        raise Unresolved
    text = render(base)
    return leaf(f"__attribute__((__vector_size__({lanes} * sizeof({text})))) {text}")
