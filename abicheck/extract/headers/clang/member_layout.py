# SPDX-License-Identifier: Apache-2.0
"""What the attributes on a class or on one of its members say about layout.

The clang JSON AST computes no offsets, so an unnamed class is spelled with the
attributes that move its members. A bare ``aligned`` (the largest alignment of
the target) and ``#pragma pack`` are printed without a value: the spelling is
then unknown, not the one of a class without them.
"""

from __future__ import annotations

from typing import Any

from ....model.resolved_type import Unresolved
from .ast_inner import ast_inner
from .type_alignment import attribute_alignments

__all__ = ["INERT_ATTRIBUTES", "layout_attributes"]

#: Attributes that leave a type and its layout as they are. A region such as
#: ``#pragma GCC visibility push(default)`` puts one on every class in it.
INERT_ATTRIBUTES = frozenset(
    {
        "AnnotateAttr",
        "AvailabilityAttr",
        "DeprecatedAttr",
        "NoDebugAttr",
        "PreferredNameAttr",
        "TypeVisibilityAttr",
        "UnavailableAttr",
        "UnusedAttr",
        "VisibilityAttr",
        "WarnUnusedResultAttr",
    }
)

#: The least alignment (bytes) a type has on every supported target. Asking for
#: no more than that changes nothing.
_LEAST_ALIGNMENT = {
    **dict.fromkeys(("short", "unsigned short", "char16_t"), 2),
    **dict.fromkeys(("int", "unsigned int", "long", "unsigned long", "float"), 4),
    **dict.fromkeys(("long long", "unsigned long long", "double", "char32_t"), 4),
}
_BYTES = frozenset({"char", "signed char", "unsigned char", "_Bool", "bool", "char8_t"})


def layout_attributes(node: dict[str, Any], held: str = "") -> str:
    """The layout attributes of *node*, a class or a member of type *held*.

    Raises :class:`Unresolved` for an attribute whose effect is not printed."""
    kinds = {
        str(child.get("kind"))
        for child in ast_inner(node)
        if isinstance(child, dict) and str(child.get("kind", "")).endswith("Attr")
    }
    stated = attribute_alignments(node)
    if kinds - {"PackedAttr", "AlignedAttr"} - INERT_ATTRIBUTES or None in stated:
        raise Unresolved
    element = held.partition("[")[0].strip()
    said = []
    if "PackedAttr" in kinds and element not in _BYTES:
        said.append("packed")
    align = max((bits for bits in stated if bits is not None), default=0) // 8
    if align > _LEAST_ALIGNMENT.get(element, 4 if element.endswith("*") else 1):
        said.append(f"aligned({align})")
    return ",".join(said)
