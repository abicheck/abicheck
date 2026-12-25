# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Header-level (L2) C++20 concept and template-constraint changes.

Compares two snapshots' ``cxx_concept_constraints`` tables (recorded by the
clang header backend, ``extract/headers/clang/concept_constraints.py``) with
the same direction rule as the L4 source lane
(``model/concept_constraint.classify_constraint_change``), so a tightened
concept is ``CONCEPT_TIGHTENED`` at either depth.

* A concept present on both sides whose constraint changed is one finding.
* A template present on both sides is compared on its *symbolic* constraint
  first: when every concept-id it names is the same, any difference lies in
  a concept body and that concept's own finding already reports it. When the
  symbolic constraints differ (a requires-clause added or removed, a concept
  swapped), each concept-id is expanded through its side's concept table and
  the expanded sets are classified. An equivalent replacement concept does
  not change the template's constraint set. Losing the public name itself is
  a separate finding. Adding a requires-clause to an unconstrained template
  is a tightening.

A side that did not model constraints (``None``) yields no finding. Two
recorded public tables establish which concept names left the selected
surface. Template and closure-alias entries are used only when they can
be paired.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterator
from typing import TYPE_CHECKING

from ..detector_registry import registry
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.concept_constraint import (
    ASSERTION_INVENTORY,
    NATIVE_TEXT_CONSTRAINTS,
    TEMPLATE_KEY_PREFIX,
    assertion_fingerprint_base,
    bound_atom_base,
    classify_constraint_change,
    conjunctive_atoms,
    constraint_digest,
    dependent_atom_base,
    fold_atom_base,
    parameter_atom_base,
    ref_atom_body,
    split_table_key,
)
from ..model.graph_identity import checkout_stable_spelling
from ..model.source_contract_evidence import public_reachability

if TYPE_CHECKING:
    from ..model import AbiSnapshot

__all__ = ["diff_concept_constraint_tables"]


def _expand(
    atoms: frozenset[str], concepts: dict[str, frozenset[str] | None]
) -> frozenset[str]:
    out: set[str] = set()
    for atom in atoms:
        ref = ref_atom_body(atom)
        if ref is not None:
            name, _, args = ref.rpartition("@")
            body = concepts.get(name)
            if body is not None:
                out.update(constraint_digest(a, args) for a in body)
                continue
        out.add(atom)
    return frozenset(out)


def _concept_atoms(table: dict[str, str]) -> dict[str, frozenset[str] | None]:
    out: dict[str, frozenset[str] | None] = {}
    for key, value in table.items():
        kind, name = split_table_key(key)
        if kind == "concept":
            out[name] = conjunctive_atoms(value)
    return out


def _comparable_atoms(atoms: frozenset[str], other: frozenset[str]) -> frozenset[str]:
    # A legacy atom with the same base carries no evidence for the refinement.
    comparable = set()
    for atom in atoms:
        base = atom
        while (
            parent := dependent_atom_base(base)
            or fold_atom_base(base)
            or parameter_atom_base(base)
            or bound_atom_base(base)
        ) is not None:
            if parent in other:
                atom = parent
                break
            base = parent
        comparable.add(atom)
    return frozenset(comparable)


def _diff_assertions(old: dict[str, str], new: dict[str, str]) -> list[Change]:
    if old.get(ASSERTION_INVENTORY) != "1" or new.get(ASSERTION_INVENTORY) != "1":
        return []
    changes = []
    for subject, old_json, new_json in _assertion_owners(old, new):
        before = _assertion_predicates(old_json)
        after = _assertion_predicates(new_json)
        if before is None or after is None:
            continue
        # An older AST may know only the opaque structure of a dependent
        # reference. Compare that observation at the precision both sides have.
        old_keys, new_keys = _comparable_assertion_keys(before, after)
        removed_keys = set(old_keys.values()) - set(new_keys.values())
        added_keys = set(new_keys.values()) - set(old_keys.values())
        removed = sorted(
            value for key, value in before.items() if old_keys[key] in removed_keys
        )
        added = sorted(
            value for key, value in after.items() if new_keys[key] in added_keys
        )
        if removed or added:
            # A template asks more of its arguments, as a new requires-clause does.
            # One that asks less takes every argument it took. An assertion
            # elsewhere held for the header itself, so it says nothing of clients.
            templated = _in_template(subject, old, new)
            grade = None
            if templated and not removed:
                grade = Verdict.API_BREAK
            elif templated and not added:
                grade = Verdict.COMPATIBLE
            changes.append(
                Change(
                    kind=ChangeKind.STATIC_ASSERT_CHANGED,
                    effective_verdict=grade,
                    symbol=subject,
                    description=f"Compile-time assertion predicates changed in {subject}",
                    old_value="\n".join(removed) or None,
                    new_value="\n".join(added) or None,
                    **public_reachability(True),
                )
            )
    return changes


def _in_template(subject: str, old: dict[str, str], new: dict[str, str]) -> bool:
    """Whether *subject* is a template on both sides, or a member of one."""
    parts = subject.split("::")
    owners = {"::".join(parts[:i]) for i in range(1, len(parts) + 1)}
    return any(
        TEMPLATE_KEY_PREFIX + owner in old and TEMPLATE_KEY_PREFIX + owner in new
        for owner in owners
    )


def _comparable_assertion_keys(
    old: dict[str, str], new: dict[str, str]
) -> tuple[dict[str, str], dict[str, str]]:
    def keys(own: dict[str, str], other: dict[str, str]) -> dict[str, str]:
        return {
            key: base if (base := assertion_fingerprint_base(key)) in other else key
            for key in own
        }

    return keys(old, new), keys(new, old)


def _assertion_owners(
    old: dict[str, str], new: dict[str, str]
) -> Iterator[tuple[str, str, str]]:
    """Pair owners whose lambda types differ only in their checkout directory."""
    grouped: list[dict[str, dict[str, str]]] = []
    for table in (old, new):
        owners: dict[str, dict[str, str]] = defaultdict(dict)
        for key, value in table.items():
            kind, subject = split_table_key(key)
            if kind == "static_assert":
                owners[checkout_stable_spelling(subject)][subject] = value
        grouped.append(owners)
    old_owners, new_owners = grouped
    for subject in sorted(old_owners.keys() | new_owners.keys()):
        before, after = old_owners.get(subject, {}), new_owners.get(subject, {})
        if len(before) <= 1 and len(after) <= 1:
            yield (
                subject,
                next(iter(before.values()), "{}"),
                next(iter(after.values()), "{}"),
            )
        else:
            # Basename and coordinates can collide across distinct headers.
            for raw in sorted(before.keys() | after.keys()):
                yield raw, before.get(raw, "{}"), after.get(raw, "{}")


def _assertion_predicates(raw: str) -> dict[str, str] | None:
    try:
        data = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(data, dict) or not all(
        isinstance(value, str) for value in data.values()
    ):
        return None
    return {key: value for key, value in data.items()}


def _overload_variants(table: dict[str, str], key: str, declaration: str) -> set[str]:
    if key in table:
        try:
            data = json.loads(table[key])
        except ValueError:
            return set()
        return (
            set(data)
            if isinstance(data, list) and all(isinstance(v, str) for v in data)
            else set()
        )
    single = table.get(declaration)
    return {single} if single is not None else set()


def _unmatched_variants(variants: set[str], other: set[str]) -> set[str]:
    other_atoms = [
        atoms for variant in other if (atoms := conjunctive_atoms(variant)) is not None
    ]
    unmatched = set()
    for variant in variants - other:
        atoms = conjunctive_atoms(variant)
        if atoms is None or all(
            _comparable_atoms(atoms, right) != _comparable_atoms(right, atoms)
            for right in other_atoms
        ):
            unmatched.add(variant)
    return unmatched


def _diff_overload_constraints(
    old: dict[str, str], new: dict[str, str]
) -> list[Change]:
    changes = []
    for key in sorted(old.keys() | new.keys()):
        kind, declaration = split_table_key(key)
        if kind != "overload":
            continue
        before, after = (
            _overload_variants(old, key, declaration),
            _overload_variants(new, key, declaration),
        )
        if not before or not after or before == after:
            continue
        removed, added = (
            _unmatched_variants(before, after),
            _unmatched_variants(after, before),
        )
        if removed or added:
            _, subject = split_table_key(declaration)
            changes.append(
                Change(
                    kind=ChangeKind.CONCEPT_CONSTRAINT_CHANGED,
                    symbol=subject,
                    description=f"Associated constraints of overloads changed: {subject}",
                    old_value="\n".join(sorted(removed)) or None,
                    new_value="\n".join(sorted(added)) or None,
                    **public_reachability(True),
                )
            )
    return changes


def _written_clause_presence(value: str) -> bool | None:
    try:
        clauses = json.loads(value)
    except ValueError:
        return None
    if not isinstance(clauses, list) or not all(
        isinstance(clause, list)
        and len(clause) == 2
        and all(isinstance(part, str) for part in clause)
        and clause[1]
        for clause in clauses
    ):
        return None
    return bool(clauses)


def _written_constraint_atoms(
    before: str, after: str
) -> tuple[frozenset[str] | None, frozenset[str] | None]:
    # Written expressions do not model subsumption. The presence of a
    # restriction is sufficient only when the other declaration was observed
    # without any associated constraints.
    old_has = _written_clause_presence(before)
    new_has = _written_clause_presence(after)
    if old_has is False and new_has is True:
        return frozenset(), frozenset({after})
    if old_has is True and new_has is False:
        return frozenset({before}), frozenset()
    return None, None


def diff_concept_constraint_tables(
    old: dict[str, str] | None, new: dict[str, str] | None
) -> list[Change]:
    """The concept-constraint findings between two recorded tables."""
    if old is None or new is None:
        return []
    written = NATIVE_TEXT_CONSTRAINTS in old
    if written != (NATIVE_TEXT_CONSTRAINTS in new):
        return []
    old_concepts, new_concepts = _concept_atoms(old), _concept_atoms(new)
    changes = _diff_assertions(old, new) + _diff_overload_constraints(old, new)
    for key in sorted(old.keys() - new.keys()):
        kind_, name = split_table_key(key)
        if kind_ == "concept":
            changes.append(
                Change(
                    kind=ChangeKind.CONCEPT_REMOVED,
                    symbol=name,
                    description=f"Public concept removed: {name}",
                    old_value=old[key],
                    **public_reachability(True),
                )
            )
    for key in sorted(new.keys() - old.keys()):
        kind_, name = split_table_key(key)
        if kind_ == "concept":
            changes.append(
                Change(
                    kind=ChangeKind.CONCEPT_ADDED,
                    symbol=name,
                    description=f"Public concept added: {name}",
                    new_value=new[key],
                    **public_reachability(True),
                )
            )
    for key in sorted(old.keys() & new.keys()):
        before, after = old[key], new[key]
        if before == after:
            # A template naming the same concept-ids is unchanged here even
            # when a concept body changed: that concept's finding reports it.
            continue
        kind_, subject = split_table_key(key)
        old_atoms, new_atoms = conjunctive_atoms(before), conjunctive_atoms(after)
        if written:
            old_atoms, new_atoms = (None, None)
            if kind_ in {"template", "lambda", "member"}:
                old_atoms, new_atoms = _written_constraint_atoms(before, after)
        if kind_ in {"template", "lambda", "member"}:
            if old_atoms is not None and new_atoms is not None:
                old_atoms = _expand(old_atoms, old_concepts)
                new_atoms = _expand(new_atoms, new_concepts)
                if old_atoms == new_atoms:
                    continue
        elif kind_ != "concept":
            continue
        if old_atoms is not None and new_atoms is not None:
            old_atoms, new_atoms = (
                _comparable_atoms(old_atoms, new_atoms),
                _comparable_atoms(new_atoms, old_atoms),
            )
        decided = classify_constraint_change(subject, old_atoms, new_atoms)
        if decided is None:
            continue
        kind, description = decided
        changes.append(
            Change(
                kind=kind,
                symbol=subject,
                description=description,
                old_value=before,
                new_value=after,
            )
        )
    return changes


@registry.detector("concept_constraints")
def _diff_concept_constraints(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    """C++20 concept / requires-clause changes the clang header backend saw."""
    return diff_concept_constraint_tables(
        old.cxx_concept_constraints, new.cxx_concept_constraints
    )
