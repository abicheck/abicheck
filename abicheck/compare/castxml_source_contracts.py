# SPDX-License-Identifier: Apache-2.0
"""Compare independently observed source contracts from CastXML XML."""

from __future__ import annotations

import json
from collections import Counter
from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..model import castxml_source_contract as keys
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.concept_constraint import (
    NATIVE_TEXT_CONSTRAINTS,
    constraint_declaration_name,
    normalize_written_constraint_key,
    split_table_key,
)
from .concept_constraints import diff_concept_constraint_tables
from .template_replay import replay_changes

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def _written_changes(
    old: AbiSnapshot, new: AbiSnapshot, before: dict[str, str], after: dict[str, str]
) -> list[Change]:
    # Structural observations decide semantic equivalence and direction where
    # both covered the subject. Written XML supplies additional subjects.
    old_structured, new_structured = (
        old.cxx_concept_constraints,
        new.cxx_concept_constraints,
    )
    if old_structured is not None and new_structured is not None:
        if (
            NATIVE_TEXT_CONSTRAINTS in old_structured
            and NATIVE_TEXT_CONSTRAINTS in new_structured
        ):
            return []
        if (
            NATIVE_TEXT_CONSTRAINTS not in old_structured
            and NATIVE_TEXT_CONSTRAINTS not in new_structured
        ):
            covered = {
                normalize_written_constraint_key(key) for key in old_structured
            } & {normalize_written_constraint_key(key) for key in new_structured}
            inventories = [
                Counter(map(constraint_declaration_name, table))
                for table in (old_structured, new_structured, before, after)
            ]

            def unmodelled(key: str) -> bool:
                kind, _ = split_table_key(key)
                if kind == "concept":
                    return key not in old_structured and key not in new_structured
                if normalize_written_constraint_key(key) in covered:
                    return False
                # The printers may spell a type alias differently. Match by
                # name only if each observation describes a unique overload.
                subject = constraint_declaration_name(key)
                return not all(inventory[subject] == 1 for inventory in inventories)

            before = {k: v for k, v in before.items() if unmodelled(k)}
            after = {k: v for k, v in after.items() if unmodelled(k)}
    return diff_concept_constraint_tables(before, after)


def _value(raw: str | None) -> tuple[str | None, object]:
    if raw is None:
        return None, None
    try:
        value: object = json.loads(raw)
    except ValueError:
        return None, None
    if (
        isinstance(value, list)
        and len(value) == 2
        and value[0] in ("value", "expression")
    ):
        return str(value[0]), value[1]
    return None, None


def _specializations(
    before: dict[str, str],
    after: dict[str, str],
    *,
    known_inventory: bool = True,
    subject: str = "Variable template specialization",
) -> list[Change]:
    changes: list[Change] = []
    comparable = (
        (before.keys() | after.keys())
        if known_inventory
        else (before.keys() & after.keys())
    )
    for name in sorted(comparable):
        prior, current = before.get(name), after.get(name)
        if prior == current:
            continue
        old_kind, old_value = _value(prior)
        new_kind, new_value = _value(current)
        if (prior is not None and old_kind is None) or (
            current is not None and new_kind is None
        ):
            continue
        if prior is not None and current is not None and old_kind != new_kind:
            continue
        kind, action = (
            (ChangeKind.CONSTANT_ADDED, "added")
            if prior is None
            else (ChangeKind.CONSTANT_REMOVED, "removed")
            if current is None
            else (ChangeKind.CONSTANT_CHANGED, "changed")
        )
        changes.append(
            Change(
                kind=kind,
                symbol=name,
                description=f"{subject} {name} {action}",
                old_value=None if prior is None else str(old_value),
                new_value=None if current is None else str(new_value),
            )
        )
    return changes


def _has_source_contracts(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[bool, str | None]:
    before, after = old.castxml_source_contracts, new.castxml_source_contracts
    if (
        before is None
        or after is None
        or ((keys.CLANG_EXPLICIT_ONLY in before) != (keys.CLANG_EXPLICIT_ONLY in after))
    ):
        return False, "requires comparable header source contracts on both sides"
    return True, None


@registry.detector(
    "castxml_source_contracts",
    requires_support=_has_source_contracts,
    support_is_trigger=True,
)
def diff_castxml_source_contracts(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.castxml_source_contracts, new.castxml_source_contracts
    if before is None or after is None or not _has_source_contracts(old, new)[0]:
        return []
    old_families, new_families = keys.group_rows(before), keys.group_rows(after)
    changes = _written_changes(
        old, new, old_families[keys.CONSTRAINT], new_families[keys.CONSTRAINT]
    )
    changes.extend(
        _specializations(
            old_families[keys.SPECIALIZATION], new_families[keys.SPECIALIZATION]
        )
    )
    changes.extend(
        _specializations(
            old_families[keys.INSTANTIATION],
            new_families[keys.INSTANTIATION],
            known_inventory=False,
        )
    )
    changes.extend(
        _specializations(
            old_families[keys.PRIMARY_TEMPLATE],
            new_families[keys.PRIMARY_TEMPLATE],
            known_inventory=False,
            subject="Variable template initializer",
        )
    )
    for prefix, kind, description in (
        (
            keys.CTOR_ACCESS,
            ChangeKind.METHOD_ACCESS_CHANGED,
            "Template constructor access changed",
        ),
        (
            keys.IMMEDIATE,
            ChangeKind.FUNC_CONSTEVAL_ADDED,
            "Function now requires constant evaluation",
        ),
        (
            keys.AGGREGATE,
            ChangeKind.TYPE_AGGREGATE_LOST,
            "Type lost aggregate initialization",
        ),
        (
            keys.STORAGE,
            ChangeKind.VAR_THREAD_LOCAL_CHANGED,
            "Thread storage duration changed",
        ),
        (keys.WEAK, ChangeKind.DECLARATION_WEAK_CHANGED, "Weak linkage changed"),
        (
            keys.LINK_NAME,
            ChangeKind.DECLARATION_ASM_LABEL_CHANGED,
            "Assembly label changed",
        ),
        (
            keys.MODULE_MEMBER,
            ChangeKind.MODULE_DECLARATION_VISIBILITY_CHANGED,
            "Direct module visibility changed",
        ),
        (
            keys.EXPLICIT,
            ChangeKind.CTOR_EXPLICIT_CONDITION_CHANGED,
            "Conditional explicit specifier changed",
        ),
        (
            keys.RECEIVER,
            ChangeKind.FUNC_PARAMS_CHANGED,
            "Object parameter declaration changed",
        ),
        (
            keys.SPECIALIZATION_PATTERN,
            ChangeKind.VARIABLE_TEMPLATE_PATTERN_CHANGED,
            "Selected variable template pattern changed",
        ),
    ):
        old_rows, new_rows = old_families[prefix], new_families[prefix]
        for name in sorted(old_rows.keys() & new_rows.keys()):
            prior, current = old_rows[name], new_rows[name]
            if prior == current:
                continue
            if prefix == keys.CTOR_ACCESS and (
                prior != "public" or current not in {"private", "protected"}
            ):
                continue
            if prefix == keys.IMMEDIATE and (prior, current) != (
                "ordinary",
                "consteval",
            ):
                continue
            if prefix == keys.AGGREGATE and (prior, current) != (
                "aggregate",
                "non-aggregate",
            ):
                continue
            if prefix == keys.LINK_NAME:
                old_origin, _, prior = prior.partition(" ")
                new_origin, _, current = current.partition(" ")
                if (
                    "asm" not in (old_origin, new_origin)
                    or not prior
                    or not current
                    or prior == current
                ):
                    continue
            if prefix == keys.EXPLICIT and not any(
                keys.is_conditional_explicit(expression)
                for expression in (prior, current)
            ):
                continue
            changes.append(
                Change(
                    kind=kind,
                    symbol=name,
                    description=f"{description}: {name}",
                    old_value=prior,
                    new_value=current,
                )
            )
    existing = {(change.symbol, change.kind) for change in changes}
    for change in replay_changes(old_families[keys.REPLAY], new_families[keys.REPLAY]):
        if (change.symbol, change.kind) not in existing:
            changes.append(change)
    return changes
