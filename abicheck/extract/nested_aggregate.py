# SPDX-License-Identifier: Apache-2.0
"""How an unnamed record reads as the type of a member of another one."""

from __future__ import annotations

from ..model.aggregate_spelling import aggregate_spelling
from ..model.entities import EmbeddedAggregate
from ..name_classification import canonicalize_type_name


def nested_member_type(inner: EmbeddedAggregate, bounds: str = "") -> str:
    """One spelling for every producer: comparison sees only this text."""
    members = tuple(
        # A record inside it is spelled already, and its kind is a part of that.
        member
        if "{" in member.type
        else member._replace(type=canonicalize_type_name(member.type))
        for member in inner.members
    )
    if inner.kind == "union":  # Its members share one offset in any order.
        members = tuple(sorted(members))
    return aggregate_spelling(inner._replace(members=members)) + bounds
