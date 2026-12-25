# SPDX-License-Identifier: Apache-2.0
"""What a class stops letting others use: friendships and member classes.

Reads the ``FRIEND_CLASS`` and ``SPECIAL_MEMBERS`` rows for
``compare/source_names`` and holds the finding a source name gets. A table
from before a family was collected proves nothing about it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import TYPE_CHECKING

from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.source_contract_evidence import public_reachability

if TYPE_CHECKING:
    from ..model.change import Change
    from .source_name_side import SourceNameSide

__all__ = ["finding", "narrowed_member_classes", "withdrawn_friends"]


def finding(
    kind: ChangeKind, symbol: str, description: str, old: str | None, new: str | None
) -> Change:
    return make_change(
        kind,
        symbol=symbol,
        name=symbol,
        description=description,
        old_value=old,
        new_value=new,
        **public_reachability(True),
    )


def _modelled(*sides: SourceNameSide) -> bool:
    return all(keys.SCOPES_MODELLED in side.table for side in sides)


def _in_library(side: SourceNameSide, name: str) -> bool:
    """Whether the library exports a member, the vtable or the type
    information of class *name*, which makes the class the library's own
    rather than one a caller defines. A symbol that only takes the class as a
    parameter says nothing about who defines it."""
    parts = name.split("::")
    encoded = "".join(f"{len(part)}{part}" for part in parts)
    nested = "N" if len(parts) > 1 else ""
    member = re.compile(rf"_Z(?:N[rVKRO]*{encoded}|T[VSIT]{nested}{encoded})")
    return any(member.match(symbol) for symbol in side.exports)


def _declares_a_use(side: SourceNameSide, name: str) -> bool:
    """Whether a function, member or variable of the headers names class
    *name*, as one that hides a class of the library's own does."""
    leaf = re.compile(rf"(?<!\w){re.escape(name.rpartition('::')[2])}(?!\w)")
    return any(
        leaf.search(spelled)
        for spelled in (
            *(f.type for t in side.types.values() for f in t.fields),
            *(v.type for v in side.variables),
            *(
                text
                for f in side.functions.values()
                for text in (f.return_type, *(p.type for p in f.params))
            ),
        )
    )


def withdrawn_friends(old: SourceNameSide, new: SourceNameSide) -> Iterator[Change]:
    """Friendships a caller's own class could have relied on.

    A befriended class the headers or the library define is the library's own
    code, which was rebuilt with the change. One they only declare can be
    either's; a declaration that uses it suggests, and does not prove, that it
    is the library's."""
    if not _modelled(old, new):
        return
    after = new.rows(keys.FRIEND_CLASS)
    patterns = new.rows(keys.TEMPLATE_CLASS)
    for row, defined in sorted(old.rows(keys.FRIEND_CLASS).items()):
        owner, _, friend = row.partition(" ")
        if row in after or defined == "defined":
            continue
        if owner not in new.types and owner not in patterns:
            continue
        record = new.types.get(friend)
        if (record is not None and not record.is_opaque) or _in_library(old, friend):
            continue
        change = finding(
            ChangeKind.CLASS_TEMPLATE_FRIEND_REMOVED,
            owner,
            f"{owner} no longer befriends {friend}, which no header defines: a "
            "caller that defines it loses access to the private members",
            f"friend {friend}",
            None,
        )
        if defined != keys.FRIEND_ONLY and _declares_a_use(old, friend):
            change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
            change.modulation_rule = "class_template_friend_removed.opaque_class"
            change.modulation_reason = (
                f"The headers declare {friend} and use it without defining it, as "
                "they do for a class of the library's own."
            )
        yield change


def narrowed_member_classes(
    old: SourceNameSide, new: SourceNameSide
) -> Iterator[Change]:
    """Member classes that are defined still and public no more.

    Only a public class has a row of its special members. The row of the class
    around it shows that the new table holds this family."""
    after = new.rows(keys.SPECIAL_MEMBERS)
    for name in sorted(old.rows(keys.SPECIAL_MEMBERS).keys() - after.keys()):
        owner, _, leaf = name.rpartition("::")
        record = new.types.get(name)
        if owner in after and record is not None and not record.is_opaque:
            yield finding(
                ChangeKind.FIELD_ACCESS_CHANGED,
                owner,
                f"The member class {name} is public no more: a caller that names "
                "it does not compile",
                f"public {leaf}",
                leaf,
            )
