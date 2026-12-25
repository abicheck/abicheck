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
from ..model.change_catalog.registry import Verdict
from ..model.concept_constraint import (
    NATIVE_TEXT_CONSTRAINTS,
    constraint_declaration_name,
    normalize_written_constraint_key,
    split_table_key,
    written_bound_implies,
)
from .concept_constraints import diff_concept_constraint_tables
from .public_surface import reconciled_function_surfaces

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


def _only_loosened(prior: str, current: str) -> bool:
    """Whether the constructor is explicit for no argument it was not before."""
    if prior in ("explicit", "explicit(true)"):
        return True
    if current in ("implicit", "explicit(false)"):
        return True
    return written_bound_implies(
        current.removeprefix("explicit(").removesuffix(")"),
        prior.removeprefix("explicit(").removesuffix(")"),
    )


def _explicit_change(name: str, prior: str, current: str) -> Change:
    change = Change(
        kind=ChangeKind.CTOR_EXPLICIT_CONDITION_CHANGED,
        symbol=name,
        description=f"Conditional explicit specifier changed: {name}",
        old_value=prior,
        new_value=current,
    )
    if _only_loosened(prior, current):
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = "explicit_condition.only_loosened"
        change.modulation_reason = (
            "Every implicit conversion the old condition allowed is still allowed."
        )
    return change


def _bare_name(declaration: str) -> str:
    """The constructor's own name, or ``operator`` for a conversion."""
    head = declaration.partition("(")[0]
    if head.startswith("operator ") or "::operator " in head:
        return "operator"
    return head.partition("<")[0].rsplit("::", 1)[-1]


def _flagged_templates(old: AbiSnapshot, new: AbiSnapshot) -> set[tuple[str, bool]]:
    """The template declarations whose own ``explicit`` flag tells the change.

    A template has no mangled name, so Clang's declarations are keyed by the
    bare one, of which only the first is compared.
    """
    before, after = reconciled_function_surfaces(old, new)
    return {
        (_bare_name(key), bool(after[key].is_explicit))
        for key in before.keys() & after.keys()
        if key == before[key].name
        and {before[key].is_explicit, after[key].is_explicit} == {False, True}
    }


def _template_specifier_changes(
    old: AbiSnapshot, new: AbiSnapshot, before: dict[str, str], after: dict[str, str]
) -> list[Change]:
    """``explicit`` that came or went whole on a template's own function.

    CastXML's inventory has no uninstantiated template, and Clang's has one
    declaration per bare name; the written rows know each of them.
    """
    if any(
        keys.CLANG_EXPLICIT_ONLY not in (side.castxml_source_contracts or {})
        for side in (old, new)
    ):
        return []
    changed = [
        name
        for name in sorted(before.keys() & after.keys())
        if {before[name], after[name]} == {"implicit", "explicit"}
    ]
    if not changed:
        return []
    subjects = Counter((_bare_name(n), after[n] == "explicit") for n in changed)
    flagged = _flagged_templates(old, new)
    return [
        Change(
            kind=ChangeKind.CTOR_EXPLICIT_ADDED
            if after[name] == "explicit"
            else ChangeKind.CTOR_EXPLICIT_REMOVED,
            # An argument type is no owner of the finding.
            symbol=f"{name.partition('(')[0]}(...)",
            description=f"Template function changed from {before[name]} to "
            f"{after[name]}: {name}",
            old_value=before[name],
            new_value=after[name],
        )
        for name in changed
        if (subject := (_bare_name(name), after[name] == "explicit")) not in flagged
        or subjects[subject] > 1
    ]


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
    old_rows, new_rows = old_families[keys.EXPLICIT], new_families[keys.EXPLICIT]
    changes.extend(
        _explicit_change(name, old_rows[name], new_rows[name])
        for name in sorted(old_rows.keys() & new_rows.keys())
        if old_rows[name] != new_rows[name]
        # The declaration's own flag reports `explicit` that came or went whole.
        and any(map(keys.is_conditional_explicit, (old_rows[name], new_rows[name])))
    )
    changes.extend(_template_specifier_changes(old, new, old_rows, new_rows))
    for prefix, kind, description in (
        (
            keys.MODULE_MEMBER,
            ChangeKind.MODULE_DECLARATION_VISIBILITY_CHANGED,
            "Direct module visibility changed",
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
