# SPDX-License-Identifier: Apache-2.0
"""D2 adapter for one raw rule, after matching and before policy.

In abicheck.diff_types._diff_type_field_pair the offset guard reads both
optional offset_bits. Its row also carries the supplied owner, qualification,
entity identity and field name. Type comparison and bit-field comparison
have separate emissions. Only the offset rows enter this projection.
"""

from __future__ import annotations

from dataclasses import dataclass

from abicheck.diff_types import _diff_type_field_pair
from abicheck.model.entities import TypeField
from abicheck.model.identity import Namespace, entity_id_for_type


@dataclass(frozen=True)
class OffsetRow:
    symbol: str
    qualified_name: str | None
    field: str | None
    old_bits: str | None
    new_bits: str | None
    owner_matches: bool


def offset_rows(
    field: str,
    namespace: str | None,
    old_bits: int | None,
    new_bits: int | None,
    old_signed: bool,
    new_signed: bool,
) -> tuple[OffsetRow, ...]:
    """Compare already matched ordinary Row fields. Keep row multiplicity."""
    owner = (
        entity_id_for_type((Namespace(namespace),), "Row")
        if namespace is not None
        else None
    )

    def member(bits: int | None, signed: bool) -> TypeField:
        return TypeField(
            name=field,
            type="signed char" if signed else "unsigned char",
            offset_bits=bits,
        )

    changes = _diff_type_field_pair(
        "Row",
        field,
        member(old_bits, old_signed),
        member(new_bits, new_signed),
        qualified_name=f"{namespace}::Row" if namespace is not None else None,
        entity_id=owner,
    )
    return tuple(
        OffsetRow(
            ch.symbol,
            ch.qualified_name,
            ch.field_name,
            ch.old_value,
            ch.new_value,
            ch.entity_id == owner,
        )
        for ch in changes
        if ch.kind.name == "TYPE_FIELD_OFFSET_CHANGED"
    )
