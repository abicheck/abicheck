# SPDX-License-Identifier: Apache-2.0
"""How an unnamed record or enum reads as the type of a member of another one."""

from __future__ import annotations

import re

from ..model.aggregate_spelling import UNNAMED_ENUM, aggregate_spelling
from ..model.entities import EmbeddedAggregate
from ..name_classification import canonicalize_type_name

_LOCATED_TAG = re.compile(r"\((?:unnamed|anonymous)[^()]*\)")
_UNNAMED_ENUM_TYPE = re.compile(
    r"enum (?:[^()]*::)?\((?:unnamed|anonymous)\b|\((?:unnamed|anonymous) enum\b|<enum>"
)
_DECLARATOR = re.compile(r"\[\w*\]|[*&]")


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


def declarator(spelling: str) -> str:
    """What *spelling* puts around its type: ``*[4]`` for ``T *[4]``."""
    return "".join(_DECLARATOR.findall(_LOCATED_TAG.sub("", spelling)))


def unnamed_enum_type(spelling: str) -> str:
    """*spelling*, with the one spelling every producer uses for a nameless enum."""
    if _UNNAMED_ENUM_TYPE.search(spelling) is None:
        return spelling
    return UNNAMED_ENUM + declarator(spelling)
