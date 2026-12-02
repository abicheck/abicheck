# SPDX-License-Identifier: Apache-2.0
"""Source-only reordering of public aggregate designators with confirmed layout."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType
from ..model.source_contract_evidence import public_reachability
from ..model.vocabulary import ScopeOrigin


def _field_layout(record: RecordType) -> dict[str, tuple[str, int | None, int | None]]:
    return {
        field.name: (field.type, field.offset_bits, field.bitfield_bits)
        for field in record.fields
    }


def aggregate_designator_change(old: RecordType, new: RecordType) -> Change | None:
    before, after = old.cxx_designator_order, new.cxx_designator_order
    if (
        before is None
        or after is None
        or before == after
        or set(before) != set(after)
        or old.origin is not ScopeOrigin.PUBLIC_HEADER
        or new.origin is not ScopeOrigin.PUBLIC_HEADER
        or old.size_bits is None
        or old.size_bits != new.size_bits
        or old.alignment_bits is None
        or old.alignment_bits != new.alignment_bits
    ):
        return None
    fields = _field_layout(old)
    new_fields = _field_layout(new)
    if tuple(fields) != before or tuple(new_fields) != after or fields != new_fields:
        return None
    if any(offset is None for _, offset, _ in fields.values()):
        return None
    name = new.qualified_name or new.name
    return make_change(
        ChangeKind.AGGREGATE_DESIGNATOR_ORDER_CHANGED,
        symbol=name,
        name=name,
        old=", ".join(before),
        new=", ".join(after),
        qualified_name=name,
        entity_id=new.entity_id or old.entity_id,
        **public_reachability(True),
    )
