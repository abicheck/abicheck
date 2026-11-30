# SPDX-License-Identifier: Apache-2.0
"""Report missing evidence for the constexpr removal comparison."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...model import AccessLevel
from ...model.name_decoration.pe_x86 import is_cxx_mangled
from ...model.surface_facts import in_public_contract, is_confirmed_true
from ._unobserved_finding import Side, UnobservedFinding

if TYPE_CHECKING:
    from ...model import AbiSnapshot

CONSTEXPR_DIMENSION = "C++ public function constexpr status (unobserved)"


def constexpr_findings(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> list[UnobservedFinding]:
    findings = []
    sides: tuple[tuple[Side, AbiSnapshot | None], ...] = (("old", old), ("new", new))
    for side, snapshot in sides:
        if snapshot is None or not (snapshot.from_headers or snapshot.ast_producer):
            continue
        count = sum(
            1
            for fn in snapshot.declarations.functions
            if (
                fn.constexpr_function_fact is None
                or not fn.constexpr_function_fact.is_present
            )
            and fn.source_header
            and (
                is_cxx_mangled(fn.mangled)
                or snapshot.language_profile in ("cpp", "sycl")
            )
            and fn.access != AccessLevel.PRIVATE
            and not fn.is_compiler_generated
            and is_confirmed_true(in_public_contract(fn))
        )
        if count:
            findings.append(
                UnobservedFinding(
                    CONSTEXPR_DIMENSION,
                    side,
                    f"{count} public function(s) lack constexpr evidence on the {side} side; re-dump the headers to assess removal.",
                )
            )
    return findings
