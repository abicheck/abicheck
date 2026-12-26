# SPDX-License-Identifier: Apache-2.0
"""Report the scoped names a caller can no longer write for a kept entity.

The entity stays declared and keeps its symbol, so no declaration detector
sees it: a nested type that became private or protected, a C-linkage function
that left its namespace, and a namespace that is no longer inline.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..diff_helpers import make_change
from ..model import source_name_table as keys
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.identity import InlineNamespace, Record
from ..model.source_contract_evidence import public_reachability
from ..model.source_name_table import decode_strings, family_rows
from ..model.unnamed_enums import ENUMERATOR_PREFIX
from .declared_scopes import ScopeLookup, scope_lookup
from .type_map_pair import type_map_key
from .version_namespaces import VersionedNames

if TYPE_CHECKING:
    from ..model import AbiSnapshot
    from ..model.change import Change
    from ..model.entities import EnumType, RecordType

_RANK = {"public": 0, "protected": 1, "private": 2}
_LISTED = 5


def _type_access(old: ScopeLookup, new: ScopeLookup) -> Iterator[Change]:
    before = family_rows(old.table, keys.NONPUBLIC_TYPE)
    after = family_rows(new.table, keys.NONPUBLIC_TYPE)
    for name in sorted(before.keys() | after.keys()):
        # A type only one side has is an addition or a removal.
        plain_old, plain_new = old.transparent(name), new.transparent(name)
        if (name not in before and not old.names_type(plain_old)) or (
            name not in after and not new.names_type(plain_new)
        ):
            continue
        was, now = before.get(name, "public"), after.get(name, "public")
        if was == now:
            continue
        kind = (
            ChangeKind.TYPE_ACCESS_CHANGED
            if _RANK[now] > _RANK[was]
            else ChangeKind.TYPE_ACCESS_WIDENED
        )
        yield make_change(
            kind,
            symbol=name,
            name=name,
            old=was,
            new=now,
            old_value=was,
            new_value=now,
            **public_reachability(True),
        )


def _c_linkage_names(old: ScopeLookup, new: ScopeLookup) -> Iterator[Change]:
    before, after = _names_by_symbol(old), _names_by_symbol(new)
    for symbol in sorted(before.keys() | after.keys()):
        was = before.get(symbol) or _global_name(old, symbol)
        now = after.get(symbol) or _global_name(new, symbol)
        if not now:
            continue  # the entity itself is gone: another detector's finding
        kept = _joined(now)
        for name in was - now:
            if new.reached(new.transparent(name)):
                if old.in_inline_namespace(name) and not new.in_inline_namespace(name):
                    yield _version_moved(name, symbol, kept)
                continue
            yield make_change(
                ChangeKind.USING_DECLARATION_REMOVED,
                symbol=name,
                name=name,
                description=(
                    f"C-linkage declaration {name} can no longer be named: "
                    f"{symbol} is now declared as {kept}"
                ),
                old_value=name,
                new_value=kept,
                **public_reachability(True),
            )


def _version_moved(name: str, symbol: str, kept: str) -> Change:
    """An inline namespace was replaced, and an alias keeps its old name."""
    return make_change(
        ChangeKind.INLINE_NAMESPACE_VERSION_BUMPED,
        symbol=symbol,
        name=name,
        qualified_name=name,
        description=(
            f"C-linkage declaration {name} is now declared as {kept}; its symbol "
            "did not change, and the old name still finds it"
        ),
        old_value=name,
        new_value=kept,
        effective_verdict=Verdict.COMPATIBLE,
        modulation_rule="inline_namespace_version_bumped.c_linkage",
        modulation_reason=(
            "the symbol of a declaration with C linkage does not encode its "
            "namespace, and every spelling of its name still finds it"
        ),
        **public_reachability(True),
    )


def _joined(names: set[str]) -> str:
    return ", ".join(sorted(names))


def _names_by_symbol(side: ScopeLookup) -> dict[str, set[str]]:
    names: dict[str, set[str]] = {}
    for name, symbol in family_rows(side.table, keys.C_LINKAGE_NAME).items():
        names.setdefault(symbol, set()).add(name)
    return names


def _global_name(side: ScopeLookup, symbol: str) -> set[str]:
    declared = any(
        entity.is_extern_c and entity.mangled == symbol
        for entity in side.functions.get(symbol, ())
    ) or any(entity.mangled == symbol for entity in side.variables.get(symbol, ()))
    return {symbol} if declared else set()


def _inline_namespaces(
    old: ScopeLookup, new: ScopeLookup, snapshots: tuple[AbiSnapshot, AbiSnapshot]
) -> Iterator[Change]:
    """A namespace that stopped being inline while it keeps its members."""
    after = family_rows(new.table, keys.NAMESPACE_TYPES)
    dropped = family_rows(old.table, keys.NAMESPACE_TYPES).keys() - after.keys()
    versions = VersionedNames(old, new, snapshots) if dropped else None
    for namespace in sorted(dropped):
        outer = old.transparent(namespace.rpartition("::")[0])
        names = [
            written
            for leaf in sorted(new.members(new.transparent(namespace)))
            if old.declares(written := f"{outer}::{leaf}" if outer else leaf)
        ]
        lost = [name for name in names if not new.reached(name)]
        other: list[str] = []
        moved: list[str] = []
        for name in names:
            if versions is None:
                break
            if versions.differs(name):
                other.append(name)
            elif versions.has_other_layout(name):
                moved.append(name)
        told = [
            text + _listing(which)
            for text, which in (
                ("its names can no longer be spelled without it: ", lost),
                ("these names find a definition with another contract: ", other),
                ("these names find a type with another layout: ", moved),
            )
            if which
        ]
        if not told:
            continue
        change = make_change(
            ChangeKind.USING_DECLARATION_REMOVED,
            symbol=namespace,
            name=namespace,
            description=(
                f"Namespace {namespace} is no longer inline, so " + "; ".join(told)
            ),
            old_value=f"inline namespace {namespace}",
            new_value=f"namespace {namespace}",
            **public_reachability(True),
        )
        if not lost and not other:
            change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
            change.modulation_rule = "inline_namespace.other_layout"
            change.modulation_reason = (
                "every use of the names still compiles and the old version stays; "
                "only an object shared by code built before and after is misread"
            )
        yield change


def _replaced_versions(old: ScopeLookup, new: ScopeLookup) -> Iterator[Change]:
    """Types whose inline namespace another one replaced: ``a::S`` is still a
    type, and ``a::v1::S`` names nothing."""
    after = family_rows(new.table, keys.NAMESPACE_TYPES)
    for namespace, types in sorted(
        family_rows(old.table, keys.NAMESPACE_TYPES).items()
    ):
        if namespace in after:
            continue
        outer = old.transparent(namespace.rpartition("::")[0])
        prefix = f"{outer}::" if outer else ""
        # A type that is gone altogether is another detector's finding.
        lost = [
            f"{namespace}::{leaf}"
            for leaf in sorted(decode_strings(types))
            if (prefix + leaf in new.versioned or new.reached(prefix + leaf))
            and not new.reached(f"{namespace}::{leaf}")
        ]
        if lost:
            yield make_change(
                ChangeKind.USING_DECLARATION_REMOVED,
                symbol=namespace,
                name=namespace,
                description=(
                    f"Inline namespace {namespace} no longer declares types that "
                    f"are still found without it: {_listing(lost)}"
                ),
                old_value=f"inline namespace {namespace}",
                new_value=None,
                **public_reachability(True),
            )


def _moved_into_class(
    new: ScopeLookup, entities: Iterable[RecordType | EnumType]
) -> Iterator[Change]:
    """Global types that a class now declares: ``S`` is ``K::S`` only.

    The type comparison pairs the two, because C reads a nested tag at file
    scope, so it finds no removal."""
    for entity in entities:
        name = entity.name
        if (
            entity.entity_id is None
            or entity.entity_id.scope
            or type_map_key(entity) != name
            or name.startswith(ENUMERATOR_PREFIX)
            or new.reached(name)
        ):
            continue
        owners = [
            found
            for declared in (new.types, new.enums)
            for found, records in declared.items()
            if found.rpartition("::")[2] == name
            and any(_in_class(record) for record in records)
        ]
        if len(owners) == 1:
            yield make_change(
                ChangeKind.TYPE_REMOVED,
                symbol=name,
                description=f"Type {name} can only be named {owners[0]} now",
                entity_id=entity.entity_id,
            )


def _in_class(entity: RecordType | EnumType) -> bool:
    scope = entity.entity_id.scope if entity.entity_id is not None else ()
    return all(isinstance(s, (Record, InlineNamespace)) for s in scope) and any(
        isinstance(s, Record) for s in scope
    )


def _listing(names: list[str]) -> str:
    listed = ", ".join(names[:_LISTED])
    more = len(names) - _LISTED
    return f"{listed} and {more} more" if more > 0 else listed


def _names_moved(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str | None]:
    moved = old.cxx_source_names != new.cxx_source_names
    return moved, None if moved else "requires a changed source name table"


@registry.detector(
    "source_scopes", requires_support=_names_moved, support_is_trigger=True
)
def diff_source_scopes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = scope_lookup(old), scope_lookup(new)
    if before is None or after is None:
        return []
    declared = old.declarations
    moved = (
        []
        if "c" in (old.language_profile, new.language_profile)
        else _moved_into_class(after, (*declared.types, *declared.enums))
    )
    return [
        *_type_access(before, after),
        *sorted(_c_linkage_names(before, after), key=lambda change: change.symbol),
        *_inline_namespaces(before, after, (old, new)),
        *_replaced_versions(before, after),
        *moved,
    ]
