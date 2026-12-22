# SPDX-License-Identifier: Apache-2.0
"""Resolve PImpl references with the same record identities as the leak walk."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from ..model.type_spelling_resolve import TypeResolver, record_key
from .internal_leak_names import INTERNAL_NAMESPACE, _candidate_type_names_indirect
from .internal_leak_paths import _identities

if TYPE_CHECKING:
    from ..model import RecordType


def public_pimpl_holders(
    types: Iterable[RecordType],
    internal_type_name: str,
    namespaces: tuple[str, ...],
) -> set[str]:
    """Match entire types, including scoped arguments of smart pointers."""
    resolver = TypeResolver(types)
    found = set()
    for rec in resolver.records.values():
        name = record_key(rec)
        if INTERNAL_NAMESPACE.matches(name, internal_namespaces=namespaces):
            continue
        for fld in rec.fields:
            ids = _identities(fld.type_identities_fact)
            if any(
                indirect
                and resolver.resolve(candidate, name, ids) == internal_type_name
                for candidate, indirect in _candidate_type_names_indirect(fld.type)
            ):
                found.add(name)
                break
    return found
