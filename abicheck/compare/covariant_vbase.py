# SPDX-License-Identifier: Apache-2.0
"""Compare primary-vtable words used for virtual-base covariance."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..demangle import demangle, demangle_batch
from ..diff_cxx_rules import owner_class_of
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.covariant_vbase import VbaseWord, covariant_vbase_lookup
from ..model.decline_category import DeclineCategory
from ..model.vocabulary import ScopeOrigin
from .declined_comparisons import record_declined
from .exported_by_mangled import exported_functions_by_mangled

if TYPE_CHECKING:
    from ..model.elf_facts import ElfMetadata
    from ..model.entities import RecordType
    from ..model.snapshot import AbiSnapshot

COVARIANT_RESULT_DECLINE = "Covariant virtual-base result "


def _declared_result_type(snapshot: AbiSnapshot, method: str) -> str | None:
    function = exported_functions_by_mangled(snapshot).get(method)
    if (
        function is None
        or function.origin != ScopeOrigin.PUBLIC_HEADER
        or not function.is_virtual
        or function.return_pointer_depth != 1
    ):
        return None
    identity = function.return_type_identities_fact
    if (
        identity is None
        or not identity.is_present
        or not identity.value
        or len(identity.value) != 1
    ):
        return None
    record = snapshot.type_by_name(identity.value[0])
    if record is None:
        return None
    return record.qualified_name or record.name


def _anchored_base(
    facts: dict[str, dict[str, VbaseWord]],
    descriptor: str,
    distance: int,
) -> tuple[str, VbaseWord] | None:
    matches = [
        (base, row)
        for base, row in facts.get(descriptor, {}).items()
        if row[0] == distance
    ]
    return matches[0] if len(matches) == 1 else None


def _retained_covariant_thunks(
    old: ElfMetadata, new: ElfMetadata, same_size: set[str]
) -> set[str]:
    """Names anchored by the same secondary slot and address point on both sides."""
    before = old.secondary_covariant_vcalls or {}
    after = new.secondary_covariant_vcalls or {}
    return {
        row[0]
        for table in same_size & before.keys() & after.keys()
        for slot, row in before[table].items()
        if (other := after[table].get(slot)) is not None and row[:2] == other[:2]
    }


def _public_virtual_bases(record: RecordType | None) -> set[str]:
    if record is None or not record.cxx_direct_bases_fact.is_present:
        return set()
    return {
        base.identity
        for base in record.cxx_direct_bases_fact.value or ()
        if base.virtual and base.access == "public"
    }


def _virtual_methods_by_signature(
    snapshot: AbiSnapshot, needed: set[str]
) -> dict[str, dict[str, list[tuple[str, str]]]]:
    methods: dict[str, dict[str, list[tuple[str, str]]]] = {}
    for name, function in exported_functions_by_mangled(snapshot).items():
        if not function.is_virtual or function.return_pointer_depth != 1:
            continue
        owner = owner_class_of(function)
        if owner is None or owner not in needed:
            continue
        result = _declared_result_type(snapshot, name)
        leading, scope, signature = (demangle(name) or "").partition(owner + "::")
        if result is None or leading or not scope:
            continue
        methods.setdefault(owner, {}).setdefault(signature, []).append((name, result))
    return methods


def _header_covariances(
    snapshot: AbiSnapshot, receivers: set[str]
) -> dict[str, set[tuple[str, str, str]]]:
    """Public direct virtual overrides with a direct virtual result conversion."""
    receiver_bases = {
        owner: _public_virtual_bases(snapshot.type_by_name(owner))
        for owner in receivers
    }
    needed = set().union(*receiver_bases.values())
    if not needed:
        return {}
    needed.update(owner for owner, bases in receiver_bases.items() if bases)

    methods = _virtual_methods_by_signature(snapshot, needed)
    candidates: dict[str, set[tuple[str, str, str]]] = {}
    for owner, bases in receiver_bases.items():
        for signature, overrides in methods.get(owner, {}).items():
            for method, result in overrides:
                record = snapshot.type_by_name(result)
                if record is None or record.is_final is not False:
                    continue
                return_bases = _public_virtual_bases(record)
                for base in bases:
                    for inherited, base_result in methods.get(base, {}).get(
                        signature, ()
                    ):
                        if base_result != result and base_result in return_bases:
                            candidates.setdefault(method, set()).add(
                                (inherited, result, base_result)
                            )
    return candidates


def _decline_unnamed_covariances(
    old: AbiSnapshot, new: AbiSnapshot, same_size: set[str], named_methods: set[str]
) -> None:
    # Header relationships establish the obligation, not the code or word
    # the unmatched thunk actually uses. Do not infer a binary change.
    names = demangle_batch(sorted(same_size))
    receivers = {
        name
        for text in names.values()
        for artifact, _, name in [(text or "").partition(" for ")]
        if artifact == "vtable" and name
    }
    before = _header_covariances(old, receivers)
    if not (before.keys() - named_methods):
        return
    after = _header_covariances(new, receivers)
    for method in sorted((before.keys() & after.keys()) - named_methods):
        contracts = before[method]
        if len(contracts) == 1 and contracts == after[method]:
            _, result, base_result = next(iter(contracts))
            record_declined(
                method,
                f"{COVARIANT_RESULT_DECLINE}of {method} ({result}*): "
                f"the declared conversion to virtual base {base_result}* has no matched "
                "covariant thunk; replay the affected call with a released client",
                category=DeclineCategory.COVARIANT_RESULT,
            )


def _verified_result_lookups(
    old: ElfMetadata, new: ElfMetadata, tables: set[str]
) -> set[tuple[str, int]]:
    before = old.secondary_covariant_vcalls or {}
    after = new.secondary_covariant_vcalls or {}
    expected = old.secondary_verified_covariant_results or {}
    current = new.secondary_verified_covariant_results or {}
    lookups: set[tuple[str, int]] = set()
    for table in tables & expected.keys() & current.keys():
        for slot, distance in expected[table].items():
            left = before.get(table, {}).get(slot)
            right = after.get(table, {}).get(slot)
            if left is None or right is None or left[:2] != right[:2]:
                continue
            lookup = covariant_vbase_lookup(left[0])
            if lookup is not None and lookup[1] == distance == current[table].get(slot):
                lookups.add(lookup)
    return lookups


def _verified_result_mismatch(
    old: ElfMetadata,
    new: ElfMetadata,
    *,
    method: str,
    table: str,
    descriptor: str,
    base: str,
    offset: int,
    before: int,
    after: int,
) -> Change | None:
    old_expected = (
        (old.rtti_verified_virtual_base_offsets or {}).get(descriptor, {}).get(base)
    )
    new_expected = (
        (new.rtti_verified_virtual_base_offsets or {}).get(descriptor, {}).get(base)
    )
    if (
        old_expected is None
        or old_expected <= 0
        or before != old_expected
        or new_expected != old_expected
    ):
        return None
    return Change(
        kind=ChangeKind.VTABLE_THUNK_OFFSET_CHANGED,
        symbol=method,
        field_name=f"{table} virtual result word at byte offset {offset}",
        old_value=str(before),
        new_value=str(after),
        description=(
            f"Covariant result of {method} uses {after:+d} from {table} "
            f"instead of the verified adjustment {before:+d} to {base}."
        ),
    )


def check_covariant_result_words(
    old: AbiSnapshot, new: AbiSnapshot, same_size: set[str]
) -> list[Change]:
    if old.elf is None or new.elf is None:
        return []
    before = old.elf.rtti_virtual_base_words or {}
    after = new.elf.rtti_virtual_base_words or {}
    old_exports = {s.name for s in old.elf.symbols}
    new_exports = {s.name for s in new.elf.symbols}
    common = old_exports & new_exports
    thunk_candidates = common | _retained_covariant_thunks(old.elf, new.elf, same_size)
    old_local = old.elf.rtti_local_vtable_sizes or {}
    new_local = new.elf.rtti_local_vtable_sizes or {}
    local_tables = (old_local.keys() | new_local.keys()) - old_exports - new_exports
    lookups = {
        lookup
        for name in thunk_candidates
        if (lookup := covariant_vbase_lookup(name)) is not None and lookup[0] in common
    }
    if same_size:
        _decline_unnamed_covariances(
            old, new, same_size, {method for method, _ in lookups}
        )
    if not lookups:
        return []

    changes: list[Change] = []
    verified = _verified_result_lookups(old.elf, new.elf, same_size)
    tables: dict[str, str | None] = {}
    for descriptor in before.keys() | after.keys():
        artifact, _, name = (demangle(descriptor) or "").partition(" for ")
        if artifact != "typeinfo" or not name:
            continue
        tables[name] = descriptor if name not in tables else None

    for method, distance in sorted(lookups):
        result = _declared_result_type(old, method)
        if result is None or result != _declared_result_type(new, method):
            continue
        result_descriptor = tables.get(result)
        table = "_ZTV" + result_descriptor[4:] if result_descriptor else None
        if table is not None and table not in same_size and table not in local_tables:
            continue
        left = (
            _anchored_base(before, result_descriptor, distance)
            if result_descriptor
            else None
        )
        right = (
            _anchored_base(after, result_descriptor, distance)
            if result_descriptor
            else None
        )
        if table is None:
            # The retained thunk still advertises a virtual result lookup.
            # Missing anchors on both sides cannot establish an unchanged word.
            detail = "result primary vtable could not be matched"
        elif (
            left is None
            or right is None
            or left[0] != right[0]
            or left[1][1] != right[1][1]
            or (
                table in local_tables
                and (table not in old_local or table not in new_local)
            )
        ):
            detail = "direct virtual-base word could not be matched"
        elif table in local_tables and old_local.get(table) != new_local.get(table):
            detail = "local primary vtable size changed"
        else:
            _, offset, old_word = left[1]
            new_word = right[1][2]
            if old_word is None or new_word is None:
                detail = f"vbase word at byte offset {offset} was unavailable"
            elif old_word != new_word:
                if (method, distance) in verified and result_descriptor is not None:
                    finding = _verified_result_mismatch(
                        old.elf,
                        new.elf,
                        method=method,
                        table=table,
                        descriptor=result_descriptor,
                        base=left[0],
                        offset=offset,
                        before=old_word,
                        after=new_word,
                    )
                    if finding is not None:
                        changes.append(finding)
                        continue
                detail = f"vbase word at byte offset {offset} changed from {old_word:+d} to {new_word:+d}"
            else:
                continue
        record_declined(
            table or method,
            f"{COVARIANT_RESULT_DECLINE}of {method} ({result}*): "
            f"{detail}; replay the affected call with a released client",
            category=DeclineCategory.COVARIANT_RESULT,
        )
    return changes
