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
    types: Iterable[RecordType], namespaces: tuple[str, ...]
) -> dict[str, set[str]]:
    """Every type a public record points to, with the records that do.

    Matches entire types, including scoped arguments of smart pointers. Built
    whole: resolving the records again for every renamed member made a compare
    with thousands of them run for many minutes.
    """
    resolver = TypeResolver(types)
    found: dict[str, set[str]] = {}
    for rec in resolver.records.values():
        name = record_key(rec)
        if INTERNAL_NAMESPACE.matches(name, internal_namespaces=namespaces):
            continue
        for fld in rec.fields:
            ids = _identities(fld.type_identities_fact)
            for candidate, indirect in _candidate_type_names_indirect(fld.type):
                if indirect:
                    target = resolver.resolve(candidate, name, ids)
                    found.setdefault(target, set()).add(name)
    return found
