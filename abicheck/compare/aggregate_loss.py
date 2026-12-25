# SPDX-License-Identifier: Apache-2.0
"""Report a class whose new constructor ends member-wise initialization.

``struct W { int a, b; };`` lets every caller write ``W{1, 2}`` and
``W{.a = 1}``. Declaring any constructor (before C++20: any user-provided one)
takes both away, with no change of layout, symbol or member. A class that
stops being an aggregate for another reason has that reason's own finding: a
private member, a virtual function, a changed base.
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

if TYPE_CHECKING:
    from ..model.change import Change


def aggregate_losses(
    before: Mapping[str, str], after: Mapping[str, str]
) -> Iterator[Change]:
    old, new = (family_rows(table, keys.AGGREGATE) for table in (before, after))
    for name in sorted(old.keys() & new.keys()):
        if '"constructors"' not in new[name] or '"members"' not in old[name]:
            continue
        yield _loss(name, old[name])


def _loss(name: str, aggregate: str) -> Change:
    members = json.loads(aggregate)["members"]
    initialized = (
        f"{name.rpartition('::')[2]}{{{', '.join(m or '{}' for m in members)}}}"
    )
    return make_change(
        ChangeKind.AGGREGATE_INITIALIZATION_LOST,
        symbol=name,
        name=name,
        description=f"{name} is no longer an aggregate: a constructor was "
        "declared, so initializing its members with braces or designators "
        f"({initialized}) no longer compiles unless a constructor takes the list",
        old_value=initialized,
        new_value="declares a constructor",
        **public_reachability(True),
    )
