# SPDX-License-Identifier: Apache-2.0
"""Let the positional template rows decide what changed in a template pattern.

A clang header record spells a pattern's types with the template parameter's
own name, so ``template <class T> T f(T)`` rewritten with ``U`` reads as a
changed signature, and its symbol is the bare name. The rows of
``model/source_name_table`` spell parameters by position and carry the
qualified name; ``compare/source_names`` compares them. A finding a record
comparison made about the same pattern is therefore

* dropped when both rows are equal: only a parameter name changed;
* dropped when both sides have a row, which ``compare/source_names`` then
  judged: it reported the change, or found every old call still valid (a
  parameter added with a default);
* dropped when ``compare/source_names`` reports the pattern as gone: one
  change, one finding, graded by a declaration no binary exports.

A clang header record of a partial specialization is a pattern too: when
``compare/source_names`` reports the specialization, it graded the members the
selected definition lost, and the record's own findings restate that.

A finding about anything without a row keeps what its detector said.
"""

from __future__ import annotations

from collections.abc import Iterator

from ..model import source_name_table as keys
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.identity import EntityId, scope_names
from ..model.snapshot import AbiSnapshot
from ..model.source_name_table import CONSTRUCTOR
from .canonical_slot_types import drop_same_type_respellings
from .template_declarations import incomparable_classes

_CHANGED = frozenset(
    {
        ChangeKind.FUNC_RETURN_CHANGED,
        ChangeKind.FUNC_PARAMS_CHANGED,
        ChangeKind.HEADER_ONLY_FUNCTION_PARAMS_CHANGED,
        ChangeKind.TEMPLATE_PARAM_TYPE_CHANGED,
        ChangeKind.TEMPLATE_RETURN_TYPE_CHANGED,
        ChangeKind.ABI_EQUIVALENT_TYPE_CHANGED,
        ChangeKind.INLINE_FUNCTION_REMOVED,
        ChangeKind.FUNC_REMOVED,
        ChangeKind.PARAM_DEFAULT_VALUE_ADDED,
    }
)
#: Reported by record comparisons only, so a row change keeps them.
_RESPELLED_ONLY = frozenset({ChangeKind.FUNC_ADDED, ChangeKind.OVERLOAD_SET_REROUTED})
_ALIASES = frozenset({ChangeKind.TYPEDEF_BASE_CHANGED, ChangeKind.TYPEDEF_REMOVED})
_LAYOUTS = frozenset({ChangeKind.TYPE_FIELD_TYPE_CHANGED, ChangeKind.TYPE_BASE_CHANGED})
_KINDS = _CHANGED | _RESPELLED_ONLY | _ALIASES | _LAYOUTS


def _scope(entity: EntityId) -> list[str]:
    return [name.partition("<")[0] for name in scope_names(entity.scope)]


def _row_key(change: Change) -> str | None:
    """The row a record finding is about, or ``None`` for a non-pattern."""
    entity = change.entity_id
    if change.kind is ChangeKind.OVERLOAD_SET_REROUTED:
        # A constructor's overload set is named by its class.
        return f"{keys.TEMPLATE_FUNCTION}{change.symbol}::{CONSTRUCTOR}"
    if entity is None or not entity.leaf_name:
        return None
    scope = _scope(entity)
    if change.kind in _ALIASES:
        return keys.TEMPLATE_ALIAS + "::".join((*scope, entity.leaf_name))
    if change.kind in _LAYOUTS:
        return keys.TEMPLATE_CLASS + "::".join((*scope, entity.leaf_name))
    # A pattern's record is keyed by its bare name; a mangled one is concrete.
    if entity.extra[:1] != ("sig",) or change.symbol != entity.leaf_name:
        return None
    leaf = entity.leaf_name
    if scope and leaf.startswith(f"~{scope[-1]}"):
        return keys.TEMPLATE_CLASS + "::".join(scope)
    if scope and leaf.partition("<")[0] == scope[-1]:
        leaf = CONSTRUCTOR
    return keys.TEMPLATE_FUNCTION + "::".join((*scope, leaf))


def _symbol(row: str) -> str:
    """The symbol ``compare/source_names`` gives a finding about *row*."""
    name = row.split(" ", 1)[1]
    if name.endswith(f"::{CONSTRUCTOR}"):
        owner = name.rpartition("::")[0]
        return f"{owner}::{owner.rsplit('::', 1)[-1]}"
    return name


def _patterns_around(change: Change) -> Iterator[str]:
    """The partial specializations *change*'s entity is or sits in, spelled as
    the rows spell them."""
    if (entity := change.entity_id) is None:
        return
    path = [*scope_names(entity.scope), entity.leaf_name or ""]
    for index, name in enumerate(path):
        if "type-parameter-" in name:
            own = name.replace("type-parameter-0-", "type-param-")
            yield "::".join((*path[:index], own))


def _written_otherwise(snap: AbiSnapshot, name: str) -> dict[str, str]:
    """Pattern records of the template *name* -> their row, where the record
    keeps an alias the row resolved: ``enable_if_t<...>`` is ``enable_if<...>::type``.

    Such a pair is told by elimination: the only row no record spells whose
    members include every field of the record.
    """
    rows = keys.decode_member_names(
        (snap.cxx_source_names or {}).get(keys.TEMPLATE_MEMBERS + name)
    )
    patterns = {
        f"{name}<{arguments}>": set(members)
        for arguments, members in rows.items()
        if keys.is_partial(arguments)
    }
    records: dict[str, set[str]] = {}
    for record in snap.declarations.types:
        full = record.qualified_name or record.name
        if full.partition("<")[0] == name and "type-parameter-" in full:
            spelled = full.replace("type-parameter-0-", "type-param-")
            records[spelled] = {member.name for member in record.fields}
    out = {}
    for spelled in records.keys() - patterns.keys():
        found = [
            pattern
            for pattern in patterns.keys() - records.keys()
            if records[spelled] <= patterns[pattern]
        ]
        if len(found) == 1:
            out[spelled] = found[0]
    return out


def _without_restated_patterns(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without record findings of a reported partial specialization."""
    reported = {
        change.symbol
        for change in changes
        if change.kind is ChangeKind.CLASS_TEMPLATE_SPECIALIZATION_CHANGED
        and "type-param-" in change.symbol
    }
    if not reported:
        return changes
    for name in {symbol.partition("<")[0] for symbol in reported}:
        for side in (old, new):
            for spelled, pattern in _written_otherwise(side, name).items():
                if pattern in reported:
                    reported.add(spelled)
    return [c for c in changes if not reported.intersection(_patterns_around(c))]


def defer_to_pattern_rows(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without the record findings the pattern rows answer."""
    changes = _without_restated_patterns(changes, old, new)
    if not any(change.kind in _KINDS for change in changes):
        return changes
    before, after = old.cxx_source_names, new.cxx_source_names
    if not before or not after:
        return changes
    if any(keys.TEMPLATES_MODELLED not in table for table in (before, after)):
        return changes
    # A row finding has no entity id; a record finding of a pattern has one.
    reported = {
        change.symbol
        for change in changes
        if change.entity_id is None and change.kind in _CHANGED | _ALIASES
    }
    incomparable = {
        keys.TEMPLATE_CLASS + name for name in incomparable_classes(before, after)
    }
    kept = []
    for change in changes:
        row = _row_key(change) if change.kind in _KINDS else None
        if row is not None and row in before:
            if change.kind in _LAYOUTS and row in incomparable:
                continue
            if before[row] == after.get(row):
                continue
            if change.kind in _CHANGED | _ALIASES and change.entity_id is not None:
                if row in after or _symbol(row) in reported:
                    continue
        kept.append(change)
    return kept


def reconcile_with_recorded_types(
    changes: list[Change], old: AbiSnapshot, new: AbiSnapshot
) -> list[Change]:
    """*changes* without those that the pattern rows answer, or whose two
    spellings name one recorded canonical type."""
    return drop_same_type_respellings(
        defer_to_pattern_rows(changes, old, new), old, new
    )
