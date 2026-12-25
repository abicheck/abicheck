# SPDX-License-Identifier: Apache-2.0
"""Whether packing would show a field that padding seems to absorb.

A field added without a size change went into padding, which a packed build does
not have, so there the record would have grown. Three kinds of added field did
not go into padding: one with no storage, a bit that shares a byte the old
bit-fields already used, and one inside an array the old record reserved.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from ..model import RecordType, TypeField
from ..model.resolved_type import FIELD_SLOT, slot_key

__all__ = ["grows_when_packed"]

_ARRAY = re.compile(r"^(.*?)((?:\[\d+\])+)$")
#: Types of one size on every data model abicheck reads.
_BYTES = {
    "bool": 1,
    "char": 1,
    "signed char": 1,
    "unsigned char": 1,
    "short": 2,
    "unsigned short": 2,
    "int": 4,
    "unsigned int": 4,
    "float": 4,
    "long long": 8,
    "unsigned long long": 8,
    "double": 8,
}


def _array_bits(text: str) -> int | None:
    match = _ARRAY.match(text)
    if match is None or match[1] not in _BYTES:
        return None
    bits = _BYTES[match[1]] * 8
    for bound in re.findall(r"\d+", match[2]):
        bits *= int(bound)
    return bits


def _bit_run(record: RecordType, added: TypeField) -> list[TypeField]:
    """The adjacent bit-fields *added* stands among."""
    run: list[TypeField] = []
    for field in record.fields:
        if field.is_bitfield and field.bitfield_bits:
            run.append(field)
        elif any(member is added for member in run):
            break
        else:
            run = []
    return run


def grows_when_packed(
    added: TypeField, old: RecordType, new: RecordType, slots: Mapping[str, str]
) -> bool:
    """*slots* are the old side's resolved field types."""
    if added.type.rstrip().endswith(("[]", "[0]")):
        return False
    if added.is_bitfield and added.bitfield_bits:
        kept = {field.name for field in old.fields}
        run = _bit_run(new, added)
        total = sum(field.bitfield_bits or 0 for field in run)
        used = sum(field.bitfield_bits or 0 for field in run if field.name in kept)
        return not used or (used + 7) // 8 != (total + 7) // 8
    if added.offset_bits is None:
        return True
    owner = old.qualified_name or old.name
    for field in old.fields:
        if field.offset_bits is None or field.offset_bits > added.offset_bits:
            continue
        text = slots.get(slot_key(FIELD_SLOT, owner, field.name), field.type)
        bits = _array_bits(text)
        if bits is not None and added.offset_bits < field.offset_bits + bits:
            return False
    return True
