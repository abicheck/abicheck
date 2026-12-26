# SPDX-License-Identifier: Apache-2.0
"""Whether two parameters match one argument equally well, by exact match.

Used for an overload that joins ``f(int)`` with further parameters that a call
can leave out. The two then tie when each argument matches both parameters
exactly ([over.ics.rank]). Which argument does depends on the reference:

======== ============ =========================================
existing added        the arguments on which both tie
======== ============ =========================================
``T``    ``T``        all (``const T &`` counts as ``T``)
``T &``  ``T``        all that the existing overload accepts
``T &&`` ``T``        all that the existing overload accepts
``T``    ``T &``      an lvalue; a temporary still calls ``T``
``T``    ``T &&``     a temporary; an lvalue still calls ``T``
======== ============ =========================================

``const T &`` against ``T &`` or ``T &&`` never ties: the other one is the
better match for the arguments that it accepts.
"""

from __future__ import annotations

from collections.abc import Callable
from enum import IntEnum
from typing import TYPE_CHECKING, Any

from .slot_types import SlotPair, SlotTypes, written_param
from .typedef_type_identity import CType, Unproven

if TYPE_CHECKING:
    from ..model.declarations import Function, Param

__all__ = ["Tie", "argument_type", "reference_tie", "tie_of"]


class Tie(IntEnum):
    """How many calls tie, or that this is not proven to be all of them."""

    NEVER = 0
    SOME = 1
    ALWAYS = 2


_REFERENCES = ("&", "&&")
#: The type nodes with qualifiers of their own.
_QUALIFIED = ("leaf", "*")


def _named(value: Any) -> Any:
    """The type without its aliases: overloads rank by the type alone."""
    if not isinstance(value, tuple) or not value:
        return value
    if value[0] != "alias":
        return tuple(_named(part) for part in value)
    target = _named(value[3])
    if not value[1]:
        return target
    if target[0] not in _QUALIFIED:
        raise Unproven
    return (target[0], target[1] | value[1], *target[2:])


def argument_type(ctype: CType) -> tuple[str, CType]:
    """The reference (``const &`` for one to const) and the argument's type."""
    ctype = _named(ctype)
    if ctype[0] not in _REFERENCES:
        return "", ctype
    referent = ctype[-1]
    if ctype[0] == "&" and referent[0] in _QUALIFIED and referent[1] == {"const"}:
        return "const &", (referent[0], frozenset(), *referent[2:])
    return ctype[0], referent


def _compared(pair: tuple[CType, CType] | None) -> Tie | None:
    """The tie of two resolved types, or ``None`` when that is not proven."""
    if pair is None:
        return None
    try:
        (one, first), (other, second) = map(argument_type, pair)
    except Unproven:
        return None
    return reference_tie(one, other) if first == second else Tie.NEVER


def reference_tie(old: str, new: str) -> Tie:
    """The table in the module docstring, for one type."""
    if old == new or new == "" or (old == "" and new == "const &"):
        return Tie.ALWAYS
    return Tie.SOME if old == "" else Tie.NEVER


def tie_of(
    old: Function,
    new: Function,
    count: int,
    types: SlotTypes,
    spelled_alike: Callable[[Param, Param], bool],
) -> Tie:
    """The least tie over the first *count* parameters of both overloads.

    Every name is looked up in the scope of the overload set. Where a type is not
    resolved, *spelled_alike* parameters are only taken to tie for some calls."""
    symbol = new.mangled if new.mangled.startswith("_Z") else old.mangled
    result = Tie.ALWAYS
    for before, after in zip(old.params[:count], new.params[:count], strict=True):
        pair = SlotPair(
            written_param(before), written_param(after), types.scopes[symbol], True
        )
        entities = {pair.old.entity, pair.new.entity} - {None}
        if len(entities) == 2:
            return Tie.NEVER
        tie = _compared(types.types[pair])
        if tie is None:
            tie = Tie.SOME if spelled_alike(before, after) else Tie.NEVER
        result = min(result, tie)
    return result
