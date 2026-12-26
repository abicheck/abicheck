# SPDX-License-Identifier: Apache-2.0
"""Units GCC before 8 wrote at link time, from what its optimizer still knew.

GCC 8 writes a translation unit's declarations when it compiles it and links to
them from ``-flto``'s own unit. Before that the whole debug info came from the
link step, where the front end's types are gone: a base class is a member
without a name, ``box<int>`` is ``box``, ``_Atomic`` and ``...`` are dropped, and
a pointer to a member function is the structure that implements it. The recorded
switches are those of every unit linked, not of one function.
"""

from __future__ import annotations

import re
from typing import Any

from ..dwarf_utils import resolve_type_die, unit_producer
from ..model.fact import Fact

__all__ = [
    "is_member_function_pointer",
    "is_optimizer_producer",
    "member_function",
    "stated_bases",
    "written_by_optimizer",
]

_LINK_TIME = re.compile(r"GNU GIMPLE ([1-7])\.")


def is_optimizer_producer(producer: str | None) -> bool:
    """Whether *producer* wrote declarations from the optimizer's types."""
    return _LINK_TIME.match(producer or "") is not None


def written_by_optimizer(cu: Any) -> bool:
    """:func:`is_optimizer_producer` for *cu*, a unit or a test's stand-in."""
    known: bool | None = getattr(cu, "_abicheck_optimizer", None)
    if known is None:
        try:
            known = is_optimizer_producer(unit_producer(cu.get_top_DIE()))
            cu._abicheck_optimizer = known
        except Exception:  # noqa: BLE001 - the walk meets and reports the defect
            return False
    return known


def stated_bases(cu: Any, facts: dict[str, Any]) -> dict[str, Any]:
    """A record's layout *facts*, its bases unknown where *cu* omits them."""
    if not written_by_optimizer(cu):
        return facts
    unknown: Fact[list[str]] = Fact.unsupported()
    return {**facts, "bases_fact": unknown, "virtual_bases_fact": unknown}


def is_member_function_pointer(die: Any) -> bool:
    """Whether *die* is the ``{__pfn, __delta}`` structure of the Itanium ABI."""
    if die.tag != "DW_TAG_structure_type" or "DW_AT_name" in die.attributes:
        return False
    names = []
    for child in die.iter_children():
        name = child.attributes.get("DW_AT_name")
        names.append(name.value if child.tag == "DW_TAG_member" and name else None)
        if len(names) > 2:
            break
    return names == [b"__pfn", b"__delta"]


def member_function(die: Any, cu: Any) -> tuple[Any, Any]:
    """The function type *die*'s ``__pfn`` points to, and the class it is in."""
    pointer = resolve_type_die(next(iter(die.iter_children())), cu)
    function: Any = resolve_type_die(pointer, cu)
    this = next(c for c in function.iter_children() if c.tag == _PARAMETER)
    owner = resolve_type_die(resolve_type_die(this, cu), cu)
    for _ in range(_MAX_QUALIFIERS):
        if owner is None or owner.tag not in _QUALIFIERS:
            return function, owner
        owner = resolve_type_die(owner, cu)
    raise ValueError("the qualifiers of an object pointer do not end")


_PARAMETER = "DW_TAG_formal_parameter"
_MAX_QUALIFIERS = 16
_QUALIFIERS = ("DW_TAG_const_type", "DW_TAG_volatile_type")
