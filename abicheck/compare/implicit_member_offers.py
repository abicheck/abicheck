# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors

"""Special members a clang-backend class still offers without spelling them.

Deleting ``~B() {}`` or ``B(const B&) = default;`` from a class makes the
compiler declare the same operation, so ``delete p``, ``B c(b)`` and
``b = c`` compile as before. castxml records the implicit member as a
function and the pair is matched; the clang backend records only what the
header spells, and its ``SPECIAL_MEMBERS`` rows say what the class offers
beyond that. This module reads those rows before the disappearance counts as a
removed declaration.

A member the old library exported is dropped only when the new library exports
the same symbol: an old client may bind to it, whatever the class offers.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, TypeVar

from ..diff_cxx_rules import itanium_qualified_name
from ..model.edge_coverage import EdgeAnswer
from ..model.mangling_scheme import itanium_encoding
from ..model.source_name_table import SPECIAL_MEMBERS, decode_mapping, family_rows
from ..model.surface_facts import is_export_confirmed_absent
from .implicit_member_surface import offered_operation

if TYPE_CHECKING:
    from ..model import AbiSnapshot, Function
    from ..model.source_graph import SourceGraphSummary
    from .edge_query import ObservedExportTable

_F = TypeVar("_F", bound="Function")

__all__ = ["declared_node_ids", "drop_members_still_offered"]

_ROW_NAME = {
    ("ctor", "default"): "default",
    ("ctor", "copy"): "copy",
    ("ctor", "move"): "move",
    ("assign", "copy"): "copy-assign",
    ("assign", "move"): "move-assign",
    ("dtor", ""): "destroy",
}

#: How a row says the operation is there for a client to use.
_USABLE = frozenset({"declared", "defaulted", "implicit"})


def _rows(snapshot: AbiSnapshot) -> dict[str, str]:
    return family_rows(snapshot.cxx_source_names or {}, SPECIAL_MEMBERS)


def _same_parts(old: AbiSnapshot, new: AbiSnapshot, owner: str) -> bool:
    """Whether *owner*'s bases and fields are the same on both sides."""
    parts = []
    for snapshot in (old, new):
        records = [
            t
            for t in snapshot.declarations.types
            if (t.qualified_name or t.name) == owner
        ]
        if len(records) != 1 or records[0].is_opaque:
            return False
        record = records[0]
        parts.append(
            (
                record.bases_fact,
                record.virtual_bases_fact,
                [(f.name, f.type, f.default) for f in record.fields],
            )
        )
    return parts[0] == parts[1]


def _still_offered(
    operation: tuple[str, str, str],
    rows: tuple[Mapping[str, str], Mapping[str, str]],
    old: AbiSnapshot,
    new: AbiSnapshot,
) -> bool:
    owner, member, form = operation
    if any(owner not in side for side in rows):
        return False
    was, now = (
        decode_mapping(side[owner]).get(_ROW_NAME[member, form]) for side in rows
    )
    if now == "unknown":
        # The class parts decide whether an implicit constructor is deleted. The
        # same parts gave the old class a usable ``= default`` one.
        return was == "defaulted" and _same_parts(old, new, owner)
    return now in _USABLE


def drop_members_still_offered(
    old_map: dict[str, _F],
    new_map: dict[str, _F],
    old: AbiSnapshot,
    new: AbiSnapshot,
    exports: tuple[ObservedExportTable, ObservedExportTable],
) -> dict[str, _F]:
    """*old_map* without the special members *new*'s class offers implicitly."""
    rows = _rows(old), _rows(new)
    if not rows[0] or not rows[1]:
        return old_map
    old_exports, new_exports = exports

    def no_export_lost(key: str) -> bool:
        return (
            not old_exports.owes_table
            or is_export_confirmed_absent(old_map[key])
            or key in new_exports
            # The hybrid front end leaves the fact open; the table answers for
            # a mangled key (a synthetic one is never in it).
            or (
                itanium_encoding(key) is not None
                and old_exports.answer(key) is EdgeAnswer.PROVEN_ABSENT
            )
        )

    served = {
        key
        for key in old_map.keys() - new_map.keys()
        if not old_map[key].is_deleted
        and no_export_lost(key)
        and (operation := offered_operation(key, old_map[key])) is not None
        and _still_offered(operation, rows, old, new)
    }
    if not served:
        return old_map
    return {key: f for key, f in old_map.items() if key not in served}


def declared_node_ids(graph: SourceGraphSummary) -> set[str]:
    """*graph*'s node ids, without special members it only saw being used.

    The type graph adds a node for an implicit constructor, destructor or
    ``operator=`` once Clang materialized it. Such a member can be declared
    only inside its class, so a node no header producer attributed is the
    implicit one: that side does not declare it privately, it does not declare
    it.
    """
    return {
        node.id
        for node in graph.nodes
        if node.attrs.get("visibility")
        or not (itanium_qualified_name(node.id.removeprefix("decl://")) or "").endswith(
            ("::{ctor}", "::{dtor}", "::{op:aS}")
        )
    }
