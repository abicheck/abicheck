# SPDX-License-Identifier: Apache-2.0
"""Which old template argument lists a changed parameter list still takes."""

from __future__ import annotations

from typing import NamedTuple

from ..model.source_name_table import parameter_marks

__all__ = [
    "ParameterListChange",
    "holds_every_value",
    "narrows",
    "parameter_list_change",
]

#: ``(signed, fewest, most)`` value bits of an integer type on the data models
#: abicheck reads. Whether ``char`` is signed is the platform's choice.
_INTEGERS: dict[str, tuple[bool | None, int, int]] = {
    "bool": (False, 1, 1),
    "char": (None, 7, 8),
    "signed char": (True, 7, 7),
    "unsigned char": (False, 8, 8),
    "short": (True, 15, 15),
    "unsigned short": (False, 16, 16),
    "int": (True, 31, 31),
    "unsigned int": (False, 32, 32),
    "long": (True, 31, 63),
    "unsigned long": (False, 32, 64),
    "long long": (True, 63, 63),
    "unsigned long long": (False, 64, 64),
}


#: A constant parameter of any type, which the argument states.
_PLACEHOLDERS = frozenset({"auto", "decltype(auto)"})
#: Each holds the values of those before it.
_FLOATS = ("float", "double", "long double")


class ParameterListChange(NamedTuple):
    #: An argument has nowhere to go, or has to be something else.
    rejects: bool
    #: A constant argument can be outside the new type's values.
    narrows: bool
    #: A constant argument only gets a type that holds all the old values.
    widens: bool

    @property
    def breaks(self) -> bool:
        return self.rejects or self.narrows


def holds_every_value(new: str, old: str) -> bool:
    """Whether a constant parameter of type *new* accepts each value one of type
    *old* did, without a narrowing conversion."""
    if new == old or new in _PLACEHOLDERS:
        return True
    was, now = _INTEGERS.get(old), _INTEGERS.get(new)
    if was is None or now is None:
        return False
    (was_signed, _, needed), (now_signed, held, _) = was, now
    return held >= needed and (was_signed is False or now_signed is True)


def narrows(new: str, old: str) -> bool | None:
    """Whether list-initialization rejects some *old* value for a *new*
    ([dcl.init.list]); ``None`` unless both are arithmetic types."""
    if not {new, old} <= _INTEGERS.keys() | set(_FLOATS):
        return None
    if new in _FLOATS:
        return old in _INTEGERS or _FLOATS.index(old) > _FLOATS.index(new)
    return old in _FLOATS or not holds_every_value(new, old)


def _kind(parameters: list[str], index: int) -> str | None:
    """What the argument at *index* has to be; a pack takes the rest."""
    if index < len(parameters):
        return parameter_marks(parameters[index])[0]
    if _ends_with_pack(parameters):
        return parameter_marks(parameters[-1])[0]
    return None


def _ends_with_pack(parameters: list[str]) -> bool:
    return bool(parameters) and parameter_marks(parameters[-1])[1]


def parameter_list_change(old: list[str], new: list[str]) -> ParameterListChange:
    """How the arguments *old* accepted fit *new*.

    A list that is only too short is ``mandatory_template_param_added``'s.
    """
    unbounded = _ends_with_pack(old)
    rejects = narrows = widens = False
    for index in range(max(len(old), len(new) + 1) if unbounded else len(old)):
        was, now = _kind(old, index), _kind(new, index)
        if was == now:
            continue
        if was is None or now is None or {was, now} & {"type", "template"}:
            rejects = True
        elif holds_every_value(now, was):
            widens = widens or now not in _PLACEHOLDERS
        else:
            narrows = True
    return ParameterListChange(rejects, narrows, widens)
