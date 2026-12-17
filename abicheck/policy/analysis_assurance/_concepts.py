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

"""Assurance gap for C++20 concepts and requires-clauses.

castxml emits no element for a concept or an uninstantiated template; its
backend reads the constraint table from the clang AST of the same header, so
without clang a tightened concept would read ``NO_CHANGE`` there. A castxml or
clang snapshot records whether its public headers declare a concept, a
``requires``-clause or a type-constraint (``AbiSnapshot.cxx_concept_header_scan``);
when either side does, every side that did not model constraints
(``AbiSnapshot.cxx_concept_constraints is None`` -- castxml without its clang
join, a multi-TU merge, no declared public set) is an unobserved dimension and
the rollup reads ``partial``. A side that modelled them
(``compare/concept_constraints.py`` compares the tables) names no gap.
Like ``_template_defaults``, this is a coverage gap, never a verdict.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...model.concept_constraint import (
    ASSERTION_INVENTORY,
    mixed_guide_constraints,
    split_table_key,
)

if TYPE_CHECKING:
    from ...model import AbiSnapshot

from ._unobserved_finding import Side, UnobservedFinding

__all__ = [
    "CONCEPT_GAP_DIMENSION",
    "concept_constraint_findings",
]

CONCEPT_GAP_DIMENSION = (
    "C++20 concepts and requires-clauses (not modelled by header backends)"
)
DEDUCTION_GUIDE_CONSTRAINT_DIMENSION = "Deduction guide constraints"


def deduction_guide_constraint_findings(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> list[UnobservedFinding]:
    if old is None:
        return []
    return [
        UnobservedFinding(
            DEDUCTION_GUIDE_CONSTRAINT_DIMENSION,
            "old",
            f"{DEDUCTION_GUIDE_CONSTRAINT_DIMENSION} for {guide} were not compared "
            f"because their representations differ (old {before}, new {after}).",
        )
        for guide, before, after in mixed_guide_constraints(
            old.cxx_deduction_guides or {}, new.cxx_deduction_guides or {}
        )
    ]


def _sides(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> tuple[tuple[Side, AbiSnapshot | None], ...]:
    return (("old", old), ("new", new))


def concept_constraint_findings(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> list[UnobservedFinding]:
    """One finding per side that did not model constraints while either
    side's public headers declare a concept or a requires-clause (or could
    not be read to rule one out). The other side counts too: a
    requires-clause *added* to a template leaves the old headers spelling
    none, and an unmodelled old side then hides the tightening as surely as
    an unmodelled new one."""
    sides = _sides(old, new)
    constrained = any(
        snap is not None and snap.cxx_concept_header_scan for _, snap in sides
    )
    findings = [
        UnobservedFinding(
            CONCEPT_GAP_DIMENSION,
            label,
            f"{CONCEPT_GAP_DIMENSION}: the {label} snapshot did not model C++20 "
            "constraints while the compared public headers declare a concept or a "
            "requires-clause (or could not be read to rule one out), so a change "
            "to a template constraint is not assessed",
        )
        for label, snap in sides
        if constrained
        and snap is not None
        and snap.cxx_concept_header_scan is not None
        and getattr(snap, "cxx_concept_constraints", None) is None
    ]
    tables = [
        (label, getattr(snap, "cxx_concept_constraints", None) or {})
        for label, snap in sides
        if snap is not None
    ]
    if any(
        split_table_key(key)[0] == "static_assert"
        for _, table in tables
        for key in table
    ):
        findings.extend(
            UnobservedFinding(
                "Static assertion predicates",
                label,
                f"The {label} snapshot did not inventory static assertion predicates. "
                "Re-extract its public headers with a Clang backend that records them.",
            )
            for label, table in tables
            if ASSERTION_INVENTORY not in table
        )
    return findings
