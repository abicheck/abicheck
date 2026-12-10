# SPDX-License-Identifier: Apache-2.0
"""Compare independently observed source contracts from CastXML XML."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..model import castxml_source_contract as keys
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.concept_constraint import NATIVE_TEXT_CONSTRAINTS, split_table_key
from .concept_constraints import diff_concept_constraint_tables

if TYPE_CHECKING:
    from ..model import AbiSnapshot


def _family(table: dict[str, str], prefix: str) -> dict[str, str]:
    return {
        key[len(prefix) :]: value
        for key, value in table.items()
        if key.startswith(prefix)
    }


def _structural_subject(key: str) -> str:
    kind, name = split_table_key(key)
    return f"{kind} {name.partition('(')[0].removesuffix(':').strip()}"


def _constraint_identity(key: str) -> str:
    # CastXML prints Clang's canonical template parameter indices. The JSON
    # consumer canonicalizes the named parameters to shorter placeholders.
    return re.sub(r"\btype-parameter-0-(\d+)\b", r"type-param-\1", key)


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
            covered = {_constraint_identity(key) for key in old_structured} & {
                _constraint_identity(key) for key in new_structured
            }
            inventories = [
                Counter(map(_structural_subject, table))
                for table in (old_structured, new_structured, before, after)
            ]

            def unmodelled(key: str) -> bool:
                kind, _ = split_table_key(key)
                if kind == "concept":
                    return key not in old_structured and key not in new_structured
                if _constraint_identity(key) in covered:
                    return False
                # The printers may spell a type alias differently. Match by
                # name only if each observation describes a unique overload.
                subject = _structural_subject(key)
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
        kind = (
            ChangeKind.CONSTANT_ADDED
            if prior is None
            else ChangeKind.CONSTANT_REMOVED
            if current is None
            else ChangeKind.CONSTANT_CHANGED
        )
        changes.append(
            Change(
                kind=kind,
                symbol=name,
                description=f"{subject} {name} {kind.value.removeprefix('constant_')}",
                old_value=None if prior is None else str(old_value),
                new_value=None if current is None else str(new_value),
            )
        )
    return changes


def _has_source_contracts(old: AbiSnapshot, new: AbiSnapshot) -> tuple[bool, str]:
    return (
        old.castxml_source_contracts is not None
        and new.castxml_source_contracts is not None,
        "",
    )


@registry.detector(
    "castxml_source_contracts",
    requires_support=_has_source_contracts,
    support_is_trigger=True,
)
def diff_castxml_source_contracts(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    before, after = old.castxml_source_contracts, new.castxml_source_contracts
    if before is None or after is None:
        return []
    changes = _written_changes(
        old, new, _family(before, keys.CONSTRAINT), _family(after, keys.CONSTRAINT)
    )
    changes.extend(
        _specializations(
            _family(before, keys.SPECIALIZATION), _family(after, keys.SPECIALIZATION)
        )
    )
    changes.extend(
        _specializations(
            _family(before, keys.INSTANTIATION),
            _family(after, keys.INSTANTIATION),
            known_inventory=False,
        )
    )
    changes.extend(
        _specializations(
            _family(before, keys.PRIMARY_TEMPLATE),
            _family(after, keys.PRIMARY_TEMPLATE),
            known_inventory=False,
            subject="Variable template initializer",
        )
    )
    for prefix, kind, description in (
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
        old_rows, new_rows = _family(before, prefix), _family(after, prefix)
        for name in sorted(old_rows.keys() & new_rows.keys()):
            prior, current = old_rows[name], new_rows[name]
            if prior == current:
                continue
            if prefix == keys.EXPLICIT and not any(
                expression.startswith("explicit(") for expression in (prior, current)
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
    return changes
