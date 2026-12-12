# SPDX-License-Identifier: Apache-2.0
"""Compare class-template access grants carried by matching records."""

from __future__ import annotations

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType


def friend_template_removals(old: RecordType, new: RecordType) -> list[Change]:
    before, after = old.cxx_friend_templates, new.cxx_friend_templates
    if before is None or after is None:
        return []
    name = new.qualified_name or new.name
    return [
        make_change(
            ChangeKind.CLASS_TEMPLATE_FRIEND_REMOVED,
            symbol=name,
            name=name,
            old=target,
            qualified_name=name,
            entity_id=new.entity_id or old.entity_id,
        )
        for target in sorted(set(before).difference(after))
    ]
