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

"""A C++20 constraint as a conjunctive set of atoms, and its direction.

Shared by the L4 source lane (``buildsource/concept_diff.py``) and the L2
clang header lane (``compare/concept_constraints.py``) so both decide a
constraint change the same way. A constraint-expression is decomposed along
its top-level conjunctions into atoms; the set is encoded as
``conj:<atom>,<atom>,...`` (sorted). A value without the prefix is an opaque
fingerprint: it proves only *that* the constraint changed.

Direction is implication: the new set implying every old atom, and not the
reverse, is a tightening (``CONCEPT_TIGHTENED``, API_BREAK). An atom implies
itself, and a bound (``sizeof(T) <= 4``, ``sizeof(T) == 4``) implies every looser
bound of the same expression (``sizeof(T) <= 8``). Two bounds of which neither
implies the other are a tightening too once a common size passes the old one and
fails the new one. Equal sets are no change. Anything else
(relaxed, rewritten, or an opaque side) is ``CONCEPT_CONSTRAINT_CHANGED``
(RISK): a relaxed constraint can still change overload resolution through
subsumption, so it is not reported as safe either.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Iterable

from .change_catalog.kinds import ChangeKind

__all__ = [
    "CONCEPT_KEY_PREFIX",
    "CONJUNCTIVE_PREFIX",
    "LAMBDA_KEY_PREFIX",
    "REF_ATOM_PREFIX",
    "TEMPLATE_KEY_PREFIX",
    "classify_constraint_change",
    "conjunctive_atoms",
    "constraint_declaration_name",
    "constraint_digest",
    "encode_bound_atom",
    "encode_conjunctive",
    "encode_fold_atom",
    "fold_atom_base",
    "normalize_written_constraint_key",
    "ref_atom_body",
    "split_table_key",
    "written_bound_implies",
]

CONJUNCTIVE_PREFIX = "conj:"
#: ``AbiSnapshot.cxx_concept_constraints`` key of a concept definition.
CONCEPT_KEY_PREFIX = "concept "
#: ``AbiSnapshot.cxx_concept_constraints`` key of a constrained-or-not template.
TEMPLATE_KEY_PREFIX = "template "
#: The primary call template of a direct, named closure alias.
LAMBDA_KEY_PREFIX = "lambda "
MEMBER_KEY_PREFIX = "member "
OVERLOAD_KEY_PREFIX = "overload "
#: A ``consteval`` function, by its symbol: it takes constant arguments only.
IMMEDIATE_KEY_PREFIX = "immediate "
#: Assertion entries share the header-constraint table and its provenance.
ASSERTION_KEY_PREFIX = "static_assert "
ASSERTION_INVENTORY = "static_assert:observed"
ASSERTION_DEPENDENT_REFS = "dependent-refs:"


def assertion_fingerprint_base(fingerprint: str) -> str:
    """The structural identity shared with snapshots without source refinements."""
    if fingerprint.startswith(ASSERTION_DEPENDENT_REFS):
        try:
            parts = json.loads(fingerprint.removeprefix(ASSERTION_DEPENDENT_REFS))
        except ValueError:
            return fingerprint
        if isinstance(parts, list) and len(parts) == 2 and isinstance(parts[0], str):
            return parts[0]
    return fingerprint


#: A concept-id atom of a template's constraint: ``ref:<concept>@<args digest>``.
REF_ATOM_PREFIX = "ref:"
_FOLD_ATOM_PREFIX = "fold-op:"
_POSITION_ATOM_PREFIX = "parameter-position:"
_DEPENDENT_ATOM_PREFIX = "dependent-ref:"
_BOUND_ATOM_PREFIX = "bound:"


NATIVE_TEXT_CONSTRAINTS = "castxml:written-constraints"

STRUCTURAL_GUIDE_CONSTRAINT = "\n  constrained "
WRITTEN_GUIDE_CONSTRAINT = "\n  written constraints "


def mixed_guide_constraints(
    before: Collection[str], after: Collection[str]
) -> list[tuple[str, str, str]]:
    """Guide signatures paired across incompatible constraint encodings."""

    def inventory(guides: Iterable[str], marker: str) -> set[str]:
        return {guide.partition(marker)[0] for guide in guides if marker in guide}

    old_structural = inventory(before, STRUCTURAL_GUIDE_CONSTRAINT)
    old_written = inventory(before, WRITTEN_GUIDE_CONSTRAINT)
    new_structural = inventory(after, STRUCTURAL_GUIDE_CONSTRAINT)
    new_written = inventory(after, WRITTEN_GUIDE_CONSTRAINT)
    return sorted(
        [
            (guide, "structural AST", "XML text")
            for guide in old_structural & new_written
        ]
        + [
            (guide, "XML text", "structural AST")
            for guide in old_written & new_structural
        ]
    )


def split_table_key(key: str) -> tuple[str | None, str]:
    """Decode a ``cxx_concept_constraints`` key into ``(kind, name)``:
    kind ``"concept"``, ``"template"``, or ``"lambda"``, or ``None`` for any other key.
    The one decoder of this module's own key encoding."""
    kind, sep, name = key.partition(" ")
    if sep and f"{kind} " in (
        CONCEPT_KEY_PREFIX,
        TEMPLATE_KEY_PREFIX,
        LAMBDA_KEY_PREFIX,
        MEMBER_KEY_PREFIX,
        OVERLOAD_KEY_PREFIX,
        ASSERTION_KEY_PREFIX,
        IMMEDIATE_KEY_PREFIX,
    ):
        return kind, name
    return None, key


def constraint_declaration_name(key: str) -> tuple[str | None, str]:
    """Read the declaration name from a key with an optional signature."""
    kind, name = split_table_key(key)
    return kind, name.partition("(")[0].removesuffix(":").strip()


def normalize_written_constraint_key(key: str) -> str:
    """Use the shared indexed spelling for Clang's outer template parameters."""
    return re.sub(r"\btype-parameter-0-(\d+)\b", r"type-param-\1", key)


def ref_atom_body(atom: str) -> str | None:
    """The ``<concept>@<args digest>`` of a concept-id atom, else ``None``."""
    head, sep, body = atom.partition(":")
    return body if sep and f"{head}:" == REF_ATOM_PREFIX else None


def encode_fold_atom(base: str, recovered: str) -> str:
    """A source-validated fold atom alongside the digest older extractors recorded."""
    return f"{_FOLD_ATOM_PREFIX}{base}@{recovered}"


def fold_atom_base(atom: str) -> str | None:
    """Return the pre-recovery digest of a source-validated fold atom."""
    return _refinement_base(atom, _FOLD_ATOM_PREFIX)


def encode_parameter_atom(base: str, positioned: str) -> str:
    """Retain compatibility with snapshots that had no requires-parameter positions."""
    return base if base == positioned else f"{_POSITION_ATOM_PREFIX}{base}@{positioned}"


def parameter_atom_base(atom: str) -> str | None:
    return _refinement_base(atom, _POSITION_ATOM_PREFIX)


def encode_dependent_atom(base: str, refs: str) -> str:
    return f"{_DEPENDENT_ATOM_PREFIX}{base}@{constraint_digest(refs)}"


def encode_bound_atom(base: str, operand: str, opcode: str, bound: int) -> str:
    """An atom comparing *operand* (its digest) with an integer constant."""
    return f"{_BOUND_ATOM_PREFIX}{base}@{operand}{opcode}{bound}"


def bound_atom_base(atom: str) -> str | None:
    """The digest an extractor that did not read bounds gave the atom."""
    return _refinement_base(atom, _BOUND_ATOM_PREFIX)


def _bound(atom: str) -> tuple[str, str, bool, int] | None:
    """``(operand, direction, strict, constant)`` of a bound atom."""
    inner = dependent_atom_base(atom) or atom
    if bound_atom_base(inner) is None:
        return None
    match = re.fullmatch(r"(\w+?)([<>=])(=?)(\d+)", inner.partition("@")[2])
    if match is None:
        return None
    operand, direction, inclusive, constant = match.groups()
    return operand, direction, not inclusive, int(constant)


def _admits(bound: tuple[str, str, bool, int], value: int) -> bool:
    _, direction, strict, constant = bound
    if value == constant:
        return not strict
    return direction != "=" and (value < constant) == (direction == "<")


def _implies(stated: str, wanted: str) -> bool:
    """Whether every type satisfying the atom *stated* satisfies *wanted*.

    ``x <= 4`` and ``x < 5`` differ for a ``double`` and not for an ``int``. The
    extractor states a bound on an integer inclusively, so a strict one next to
    an inclusive one means the type is unknown, and no direction is proved.
    """
    if stated == wanted:
        return True
    ours, theirs = _bound(stated), _bound(wanted)
    if ours is None or theirs is None or ours[0] != theirs[0]:
        return False
    if ours[1] == "=":
        return _admits(theirs, ours[3])
    if ours[1] != theirs[1]:
        return False
    _, direction, strict, constant = ours
    _, _, wanted_strict, wanted_constant = theirs
    if constant == wanted_constant:
        return strict or not wanted_strict
    distance = (
        wanted_constant - constant if direction == "<" else (constant - wanted_constant)
    )
    return distance > (1 if wanted_strict and not strict else 0)


def written_bound_implies(stated: str, wanted: str) -> bool:
    """Whether the written comparison *stated* implies *wanted*.

    Only ``sizeof``/``alignof`` of one template parameter, named by its
    position, against a decimal constant is read. Any other operand is a name
    that can mean another type in each version, and implies nothing.
    """

    def atom(text: str) -> str:
        match = re.fullmatch(
            r"((?:sizeof|alignof)\s*\(type-param(?:-\d+)+\))\s*([<>]=?|==)\s*(0|[1-9]\d*)",
            text.strip(),
        )
        if match is None:
            return ""
        operand, opcode, constant = match.groups()
        return encode_bound_atom(
            "written", constraint_digest(operand), opcode, int(constant)
        )

    ours, theirs = atom(stated), atom(wanted)
    return bool(ours and theirs) and _implies(ours, theirs)


def dependent_atom_base(atom: str) -> str | None:
    if atom.startswith(_DEPENDENT_ATOM_PREFIX):
        # The base may already carry a parameter-position refinement.
        base, sep, digest = atom.removeprefix(_DEPENDENT_ATOM_PREFIX).rpartition("@")
        if base and sep and digest:
            return base
    return None


def _refinement_base(atom: str, prefix: str) -> str | None:
    if not atom.startswith(prefix):
        return None
    base, sep, recovered = atom[len(prefix) :].partition("@")
    return base if base and sep and recovered else None


def constraint_digest(*parts: str) -> str:
    """A short, stable digest of *parts* (one atom, or an atom's arguments)."""
    return hashlib.blake2b("\x1f".join(parts).encode(), digest_size=12).hexdigest()


def encode_conjunctive(atoms: Iterable[str]) -> str:
    """``conj:`` plus the sorted, de-duplicated *atoms*."""
    return CONJUNCTIVE_PREFIX + ",".join(sorted(set(atoms)))


def conjunctive_atoms(value: str | None) -> frozenset[str] | None:
    """The atom set a ``conj:`` value encodes; ``None`` for an opaque value."""
    if not value or not value.startswith(CONJUNCTIVE_PREFIX):
        return None
    body = value[len(CONJUNCTIVE_PREFIX) :]
    return frozenset(a for a in body.split(",") if a)


def _implies_all(stated: frozenset[str], wanted: frozenset[str]) -> bool:
    return all(
        any(_implies(s, w) for s in stated) or _pinned(stated, w) for w in wanted
    )


def _pinned(stated: frozenset[str], wanted: str) -> bool:
    """Whether ``x == 4`` follows from ``x <= 4`` and ``x >= 4``."""
    theirs = _bound(wanted)
    if theirs is None or theirs[1] != "=":
        return False
    ours = {b for s in stated if (b := _bound(s)) is not None and b[0] == theirs[0]}
    return {(b[1], b[2]) for b in ours if b[3] == theirs[3]} >= {
        ("<", False),
        (">", False),
    }


def _rejected_value(old: frozenset[str], new: frozenset[str]) -> int | None:
    """A size the *old* bounds admit and a *new* one does not.

    Beside other requirements only the sizes that both integers and floating-point
    numbers have are tried, because the others may be excluded there.
    """
    before = [b for a in old if (b := _bound(a)) is not None]
    others = {a for a in old if _bound(a) is None}
    for atom in sorted(new - old):
        bound = _bound(atom)
        same = [b for b in before if bound is not None and b[0] == bound[0]]
        if bound is None or not same or len(same) != len(before):
            continue
        for value in (4, 8) if others else (1, 2, 4, 8, 16):
            if all(_admits(b, value) for b in same) and not _admits(bound, value):
                return value
    return None


def classify_constraint_change(
    subject: str,
    old_atoms: frozenset[str] | None,
    new_atoms: frozenset[str] | None,
) -> tuple[ChangeKind, str] | None:
    """``(kind, description)`` for a changed constraint of *subject*, or
    ``None`` when the two atom sets are equal. The caller has already
    established that the two encoded values differ."""
    if old_atoms is None or new_atoms is None:
        return (
            ChangeKind.CONCEPT_CONSTRAINT_CHANGED,
            f"Concept constraint changed: {subject} (no structured constraint "
            "on one side; direction not decidable)",
        )
    if old_atoms == new_atoms:
        return None
    keeps_old = _implies_all(new_atoms, old_atoms)
    kept_by_old = _implies_all(old_atoms, new_atoms)
    if keeps_old and not kept_by_old:
        added = (
            f"+{len(new_atoms - old_atoms)} requirement(s), none removed"
            if old_atoms < new_atoms
            else "a stricter bound, no requirement dropped"
        )
        return (
            ChangeKind.CONCEPT_TIGHTENED,
            f"Concept constraint tightened: {subject} ({added})",
        )
    if kept_by_old and not keeps_old:
        dropped = (
            f"-{len(old_atoms - new_atoms)} requirement(s)"
            if new_atoms < old_atoms
            else "a looser bound"
        )
        return (
            ChangeKind.CONCEPT_CONSTRAINT_CHANGED,
            f"Concept constraint relaxed: {subject} ({dropped}); may change "
            "overload resolution, no compile failure proven",
        )
    if keeps_old:
        return (
            ChangeKind.CONCEPT_CONSTRAINT_CHANGED,
            f"Concept constraint rewritten: {subject} (an equivalent bound); may "
            "change overload resolution, the accepted types are the same",
        )
    rejected = _rejected_value(old_atoms, new_atoms)
    if rejected is not None:
        return (
            ChangeKind.CONCEPT_TIGHTENED,
            f"Concept constraint changed: {subject} (a bound that admitted "
            f"{rejected} rejects it now)",
        )
    return (
        ChangeKind.CONCEPT_CONSTRAINT_CHANGED,
        f"Concept constraint changed: {subject} (requirements both "
        "added and removed; strictness not decidable)",
    )
