# SPDX-License-Identifier: Apache-2.0
"""Report a class that a caller can no longer initialize member by member.

``struct W { int a, b; };`` lets every caller write ``W{1, 2}`` and
``W{.a = 1}``. Declaring any constructor (before C++20: any user-provided one)
takes both away, with no change of layout, symbol or member. So does a new
private or protected data member, which can fit into the padding. A class that
stops being an aggregate for another reason has that reason's own finding: a
member that lost its access, a virtual function, a changed base.
"""

from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import family_rows
from ..model.vocabulary import AccessLevel

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.entities import RecordType


def aggregate_losses(
    before: Mapping[str, str],
    after: Mapping[str, str],
    records: Mapping[str, RecordType],
) -> Iterator[Change]:
    """The findings of two name tables; *records* are the new side's classes."""
    old, new = (family_rows(table, keys.AGGREGATE) for table in (before, after))
    for name in sorted(old):
        declares_constructor = '"constructors"' in new.get(name, "")
        if '"members"' in old[name] and (declares_constructor or name not in new):
            yield from _lost(name, old[name], declares_constructor, records.get(name))


def _lost(
    name: str, aggregate: str, declares_constructor: bool, record: RecordType | None
) -> Iterator[Change]:
    members = json.loads(aggregate)["members"]
    if declares_constructor:
        yield _loss(name, members, "declares a constructor")
    elif hidden := _new_hidden_member(record, members):
        yield _loss(name, members, f"declares {hidden}")


def _new_hidden_member(record: RecordType | None, known: list[str]) -> str | None:
    if record is None:
        return None
    return next(
        (
            f"the {field.access.value} member {field.name}"
            for field in record.fields
            if field.access in (AccessLevel.PRIVATE, AccessLevel.PROTECTED)
            and field.name not in known
        ),
        None,
    )


def _loss(name: str, members: list[str], reason: str) -> Change:
    initialized = (
        f"{name.rpartition('::')[2]}{{{', '.join(m or '{}' for m in members)}}}"
    )
    return make_change(
        ChangeKind.AGGREGATE_INITIALIZATION_LOST,
        symbol=name,
        name=name,
        description=f"{name} is no longer an aggregate: it {reason}, so "
        "initializing its members with braces or designators "
        f"({initialized}) no longer compiles unless a constructor takes the list",
        old_value=initialized,
        new_value=reason,
        **public_reachability(True),
    )
