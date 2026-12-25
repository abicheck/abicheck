# SPDX-License-Identifier: Apache-2.0
"""The name of a ``DW_TAG_atomic_type``.

In a C type unit GCC loses a typedef of an atomic type: for
``typedef _Atomic(int) T; struct S { const T *p; };`` it writes an atomic,
const *base type* named ``T``. ``T`` is atomic already, so a second ``_Atomic``
would make the member differ from the same one compiled without type units.
The typedef itself, and one it was declared through, may be recorded nowhere.
"""

from __future__ import annotations

import re
from typing import Any

from ..dwarf_utils import attr_str, resolve_type_die, unit_producer
from ..model.atomic_spelling import atomic_spelling
from ..model.debug_vocabulary import ATOMIC_TYPEDEFS
from ..model.fundamental_type import FUNDAMENTAL_KEYWORDS
from .extraction_limitations import record_vocabulary_gap

__all__ = ["atomic_name"]

_CV = frozenset({"DW_TAG_const_type", "DW_TAG_volatile_type"})
_MAX_QUALIFIERS = 16
#: GCC's own types have reserved names (``_Decimal64``, ``__int128``), keywords
#: or several words.
_USER_NAME = re.compile(r"(?!__|_[A-Z])[^\W\d]\w*")


def _is_lost_typedef(die: Any, cu: Any) -> bool:
    """Whether the element of the atomic type *die* is a base type that GCC
    gave the name of a typedef."""
    element = resolve_type_die(die, cu)
    for _ in range(_MAX_QUALIFIERS):  # a malformed one may refer to itself
        if element is None or element.tag not in _CV:
            break
        element = resolve_type_die(element, element.cu)
    if element is None or element.tag != "DW_TAG_base_type":
        return False
    name = attr_str(element, "DW_AT_name")
    if name in FUNDAMENTAL_KEYWORDS or not _USER_NAME.fullmatch(name):
        return False
    producer = unit_producer(element.cu.get_top_DIE())
    return not producer or producer.startswith("GNU C")  # none in a type unit


def atomic_name(die: Any, cu: Any, element: str) -> str:
    """The spelling of the atomic type *die*, whose element is spelled so."""
    if not _is_lost_typedef(die, cu):
        return atomic_spelling(element)
    record_vocabulary_gap(ATOMIC_TYPEDEFS)
    return element
