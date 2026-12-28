# SPDX-License-Identifier: Apache-2.0
"""Itanium secondary virtual thunks visible in an ELF export table."""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import TypeAlias

from .covariant_vbase import covariant_receiver_lookup

_FIXED_THUNK = re.compile(r"_ZThn([1-9][0-9]{0,8})_(N.+)D1Ev")
_VIRTUAL_THUNK = re.compile(r"_ZTvn?[0-9]{1,9}_(n?[0-9]{1,9})_(N.+)D1Ev")
_VIRTUAL_METHOD = re.compile(r"_ZTvn?[0-9]{1,9}_n([0-9]{1,9})_(N.+)")
_DESTRUCTOR_ENDINGS = ("D0Ev", "D1Ev", "D2Ev")
MethodVcall: TypeAlias = tuple[str, int, int | None]
MethodVcalls: TypeAlias = dict[str, dict[str, MethodVcall]]
SlotPair: TypeAlias = tuple[int, str | None, str | None]
ThunkPairs: TypeAlias = dict[tuple[str, str], str | None]


def virtual_lookup_offset(complete: str, address_point: int) -> int | None:
    """Return the aligned byte offset of the vcall word inside this vtable."""
    match = _VIRTUAL_THUNK.fullmatch(complete)
    if match is None or not match[1].startswith("n"):
        return None
    distance = int(match[1][1:])
    if distance < 24 or distance % 8 or distance > address_point:
        return None
    return address_point - distance


def exported_virtual_methods(names: set[str]) -> dict[str, int]:
    """Map exported method thunks to the backward distance of their receiver word."""
    methods: dict[str, int] = {}
    for name in names:
        if name.startswith("_ZTc"):
            lookup = covariant_receiver_lookup(name)
            if lookup is not None and lookup[0] in names:
                methods[name] = lookup[1]
            continue
        if not name.startswith("_ZTv") or name.endswith(_DESTRUCTOR_ENDINGS):
            continue
        match = _VIRTUAL_METHOD.fullmatch(name)
        if match is None or "_Z" + match[2] not in names:
            continue
        distance = int(match[1])
        if distance >= 24 and distance % 8 == 0:
            methods[name] = distance
    return methods


def exported_destructor_pairs(
    names: Iterable[str],
) -> dict[str, ThunkPairs]:
    """Map each vtable's ordered (complete, deleting) thunks to their constraint.

    For fixed adjustments the constraint is the offset-to-top magnitude.
    Virtual thunk names encode a vcall lookup displacement instead, so their
    secondary address point has to be corroborated by the two slot targets.
    """
    exports = set(names)
    tables = {}
    for name in exports:
        if name.startswith("_ZTV"):
            owner = name[4:]
            encoding = (
                owner[:-1]
                if owner.startswith("N") and owner.endswith("E")
                else "N" + owner
            )
            tables[encoding] = name
    pairs: dict[str, ThunkPairs] = {}
    for complete in exports:
        fixed = _FIXED_THUNK.fullmatch(complete)
        virtual = None if fixed else _VIRTUAL_THUNK.fullmatch(complete)
        if fixed:
            adjustment, encoding = fixed.groups()
        elif virtual:
            adjustment, encoding = None, virtual[2]
        else:
            continue
        deleting = complete[:-4] + "D0Ev"
        if encoding in tables and deleting in exports:
            pairs.setdefault(tables[encoding], {})[complete, deleting] = adjustment
    return pairs
