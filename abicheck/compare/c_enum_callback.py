# SPDX-License-Identifier: Apache-2.0
"""A compatible C enumeration parameter in a callback typedef.

C23 6.7.3.3 and 6.2.7. A fixed enumeration is compatible with its
underlying type. Equal pointer representations alone prove nothing about
the call. Restrict this refinement to a single parameter, int result,
and a positive unsigned char fact (never the legacy default int).
"""

from __future__ import annotations

from ..model.abi_fundamental import Indirection
from ..model.snapshot import AbiSnapshot
from .slot_types import SlotPair, SlotTypes
from .typedef_type_identity import CType


def _parameter(t: CType) -> str | None:
    match t:
        case (
            "*",
            cv,
            ("()", (("leaf", arg_cv, name),), False, ("leaf", result_cv, "int")),
        ) if not (cv or arg_cv or result_cv):
            return str(name)
        case _:
            return None


def compatible_enum_callback(
    slot: SlotPair, index: SlotTypes, old: AbiSnapshot, new: AbiSnapshot
) -> bool:
    if not (
        index.c_mode and index.sysv_amd64 and old.from_headers and new.from_headers
    ):
        return False
    for written in (slot.old, slot.new):
        fact = written.abi
        if fact is None or not fact.is_present or fact.value is None:
            return False
        pointer = fact.value
        if pointer.indirection is not Indirection.POINTER or (
            pointer.size,
            pointer.align,
            pointer.lanes,
        ) != (8, 8, 0):
            return False
    types = index.types[slot]
    if not types:
        return False
    a, b = map(_parameter, types)
    if a == "char unsigned":
        a, b = b, a
    if not a or b != "char unsigned":
        return False
    keyword, _, tag = a.partition(" ")
    if keyword != "enum" or not tag:
        return False
    for snap in (old, new):
        matches = [
            e for e in snap.declarations.enums if (e.qualified_name or e.name) == tag
        ]
        if (
            len(matches) != 1
            or matches[0].is_scoped
            or matches[0].underlying_type != "unsigned char"
        ):
            return False
    return True
