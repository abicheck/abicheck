# SPDX-License-Identifier: Apache-2.0
"""Compare a field retype using the lexical identity of its direct specialization."""

from __future__ import annotations

from dataclasses import replace

from ..diff_helpers import cross_tier_transition
from ..model.availability import FactStatus
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.entities import RecordType
from ..model.execution_cache import memoized_property
from ..model.snapshot import AbiSnapshot
from ..model.type_spelling_resolve import TypeResolver, record_key, split_components

_AST_RETYPE = {ChangeKind.TYPE_FIELD_TYPE_CHANGED, ChangeKind.UNION_FIELD_TYPE_CHANGED}
_DWARF_RETYPE = ChangeKind.STRUCT_FIELD_TYPE_CHANGED


class _Side:
    def __init__(self, snapshot: AbiSnapshot) -> None:
        self.layout = snapshot.declarations.debug_layout
        self.declarations = snapshot.declarations

    @memoized_property
    def headers(self) -> dict[str, RecordType]:
        return {record_key(r): r for r in self.declarations.types}

    @memoized_property
    def resolver(self) -> TypeResolver:
        return TypeResolver(
            self.headers.values(),
            (
                *self.declarations.typedefs_qualified,
                *(e.qualified_name or e.name for e in self.declarations.enums),
            ),
        )

    def spellings(self, owner: str, field: str) -> tuple[str, str, str, str] | None:
        if self.layout is None or owner in self.layout.struct_odr_conflicts:
            return None
        header = self.headers.get(owner)
        binary = self.layout.structs.get(owner)
        if header is None or binary is None:
            return None
        ast = [f for f in header.fields if f.name == field]
        debug = [f for f in binary.fields if f.name == field]
        if len(ast) != 1 or len(debug) != 1 or not debug[0].qualified_type_name:
            return None
        original = ast[0].type
        head, marker, _ = original.partition("<")
        if (
            not marker
            or not original.rstrip().endswith(">")
            or not all(
                part.isidentifier()
                for part in head.strip().removeprefix("::").split("::")
            )
            or '"' in original
            or "'" in original
        ):
            return None
        qualified = self.resolver.qualify_in_scope(original, owner)
        # CastXML additionally records the exact identity of an otherwise
        # unqualified specialization. Use it only for the outer type.
        fact = ast[0].type_identities_fact
        if fact is not None and fact.status is FactStatus.PRESENT and fact.value:
            leaf = split_components(original)[-1].split("<", 1)[0]
            candidates = [
                identity
                for identity in fact.value
                if split_components(identity)[-1].startswith(f"{leaf}<")
            ]
            if len(candidates) == 1 and "::" not in original.split("<", 1)[0]:
                qualified = candidates[0]
        return (
            original,
            debug[0].type_name,
            qualified,
            debug[0].qualified_type_name,
        )


class QualifiedFieldTransitions:
    """Only enrich transitions seen in both producers for the same member."""

    def __init__(self, old: AbiSnapshot, new: AbiSnapshot) -> None:
        self.old = _Side(old)
        self.new = _Side(new)

    def __call__(self, change: Change, symbol: str) -> tuple[object, object] | None:
        field = change.field_name
        if field is None or change.kind not in _AST_RETYPE | {_DWARF_RETYPE}:
            return cross_tier_transition(change)
        owner = symbol.removesuffix(f"::{field}")
        before = self.old.spellings(owner, field)
        after = self.new.spellings(owner, field)
        if before is None or after is None:
            return cross_tier_transition(change)
        idx = int(change.kind == _DWARF_RETYPE)
        if (change.old_value, change.new_value) != (before[idx], after[idx]):
            return cross_tier_transition(change)
        return cross_tier_transition(
            replace(change, old_value=before[2 + idx], new_value=after[2 + idx])
        )
