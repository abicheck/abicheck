# SPDX-License-Identifier: Apache-2.0
"""Report an implicit special member operation a class no longer offers.

CastXML records every implicit member as a function, and the function
comparison reports its loss. A clang-backend snapshot records only what the
header spells; ``SPECIAL_MEMBERS`` rows carry the rest. The caller compares
them only between two such snapshots.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import decode_mapping
from .aggregate_templates import takes_no_values

if TYPE_CHECKING:
    from ..model.change import Change

#: A move that is lost with its copy is one change: the copy names it.
_SERVED_BY = {"move": "copy", "move-assign": "copy-assign"}
_MEMBER = {
    "default": "{leaf}()",
    "copy": "{leaf}(const {leaf}&)",
    "move": "{leaf}({leaf}&&)",
    "copy-assign": "operator=(const {leaf}&)",
    "move-assign": "operator=({leaf}&&)",
    "destroy": "~{leaf}()",
}


def lost_special_members(
    before: Mapping[str, str], after: Mapping[str, str], table: Mapping[str, str]
) -> Iterator[Change]:
    """*table* holds the source names of the new release: a constructor template
    is no special member and still serves a caller that gives no value."""
    for owner in sorted(before.keys() & after.keys()):
        was, now = (decode_mapping(rows[owner]) for rows in (before, after))
        lost = {
            operation
            for operation, how in was.items()
            if how == "implicit" and operation not in now
        }
        if "default" in lost and takes_no_values(table, owner):
            lost.remove("default")
        for operation in sorted(lost):
            if _SERVED_BY.get(operation) in lost:
                continue
            member = _MEMBER[operation].format(leaf=owner.rsplit("::", 1)[-1])
            yield make_change(
                ChangeKind.INLINE_FUNCTION_REMOVED,
                symbol=f"{owner}::{member}",
                name=f"{owner}::{member}",
                description=f"{owner} no longer offers the implicit {member}",
                old_value=member,
                new_value=None,
                **public_reachability(True),
            )
