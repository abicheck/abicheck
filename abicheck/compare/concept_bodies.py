# SPDX-License-Identifier: Apache-2.0
"""What a concept-id stands for: the atoms of the concepts it names."""

from __future__ import annotations

from ..model.concept_constraint import (
    conjunctive_atoms,
    constraint_digest,
    ref_atom_body,
    split_table_key,
)


def expand_concepts(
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


def concept_atoms(table: dict[str, str]) -> dict[str, frozenset[str] | None]:
    out: dict[str, frozenset[str] | None] = {}
    for key, value in table.items():
        kind, name = split_table_key(key)
        if kind == "concept":
            out[name] = conjunctive_atoms(value)
    return out
