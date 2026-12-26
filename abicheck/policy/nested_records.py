# SPDX-License-Identifier: Apache-2.0
"""Which records are members of another record, and which a caller can name.

A member class is part of its owner's surface when it is public: it needs no
signature that mentions it. No record says how it is nested, so the public
ones are read from ``AbiSnapshot.cxx_source_names``, whose special-member
rows cover exactly the classes a caller can name.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..model.source_name_table import SPECIAL_MEMBERS, family_rows

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["nested_in_known_record", "public_member_classes", "record_identities_of"]


def record_identities_of(snap: AbiSnapshot) -> set[str]:
    """Exact record identities, excluding unqualified aliases of nested records."""
    return {rec.qualified_name or rec.name for rec in snap.declarations.types}


def nested_in_known_record(qname: str, record_identities: set[str]) -> bool:
    """Whether the immediately enclosing scope is itself a record."""
    if "::" not in qname:
        return False
    owner = qname.rsplit("::", 1)[0]
    return owner in record_identities


def public_member_classes(snap: AbiSnapshot) -> dict[str, list[str]]:
    """The classes each record declares in its public section, qualified."""
    members: dict[str, list[str]] = {}
    for name in family_rows(snap.cxx_source_names or {}, SPECIAL_MEMBERS):
        owner, _, leaf = name.rpartition("::")
        if owner and leaf:
            members.setdefault(owner, []).append(name)
    return members
