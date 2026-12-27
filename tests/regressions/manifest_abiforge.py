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
"""Bug classes of the abiforge expectation layer: ADR-084 at reconcile, and the carrier/licence rules."""

from __future__ import annotations

from .bug_class_schema import BugClass

ABIFORGE_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="abiforge.import_oracle_loader_diagnostic",
        invariant=(
            "The wheel import oracle recognizes the expected missing symbol in "
            "both glibc and musl diagnostics and rejects similarly named "
            "symbols and unrelated import failures."
        ),
        # The original campaign PR and the review that reported the musl mismatch.
        fixed_by=(2345,),
        seed_tests=("tests/test_abiforge_abi3_wheels.py",),
        axes={"diagnostic": ("glibc", "musl", "near-match", "unrelated")},
    ),
    BugClass(
        id="abiforge.expectation.observed_only_where_recorded",
        invariant=(
            "An edit's expected ground truth claims only what the configuration "
            "records: a build-flag edit is observable only where a carrier atom "
            "(DWARF or build data) records the flag, and a RISK-level verdict is "
            "licensed only by a binary fact an independent read confirms. A "
            "stripped-headers cell that expects a flag-induced layout change, or "
            "a RISK with no confirmed canary loss, reads a checker's correct "
            "answer as a false clean or a false positive."
        ),
        fixed_by=(2091,),
        seed_tests=(
            "tests/test_abiforge_build_flag_carrier.py",
            "tests/test_abiforge_binary_licence.py",
        ),
    ),
    BugClass(
        id="abiforge.expectation.source_break_disclosed_at_binary_depth",
        invariant=(
            "With no header or source evidence, a source-only break is judged "
            "correct only as a disclosed COMPATIBLE_WITH_RISK (ADR-084). An "
            "undisclosed or clean verdict for it is a false clean, and a "
            "disclosed downgrade is not a clean verdict. The rule applies to "
            "every binary-gated kind, not one cell."
        ),
        fixed_by=(2091,),
        seed_tests=("tests/test_abiforge_binary_gate.py",),
        public_surfaces=(),
        axes={
            "kind": (
                "FIELD_BECAME_CONST",
                "FIELD_ACCESS_CHANGED",
                "TYPE_REMOVED",
                "METHOD_ACCESS_CHANGED",
            ),
            "verdict": ("COMPATIBLE", "NO_CHANGE", "COMPATIBLE_WITH_RISK", "API_BREAK"),
            "disclosed": ("yes", "no"),
            "evidence": ("binary and DWARF", "with headers"),
        },
    ),
    BugClass(
        id="classification.lane_missing_a_fact_another_lane_carries",
        invariant=(
            "A detector whose fact one evidence lane encodes reads it there: a "
            "mangled name's parameter types (SYCL_OVERLOAD_SET_REMOVED at {B}), "
            "a system typedef or class call trait a public declaration reaches "
            "(TIME64_ABI_CHANGED, VALUE_ABI_TRAIT_CHANGED on the GCC header "
            "backend as on CastXML), and a threshold sums every finding shape "
            "it counts (versioned-scheme pairs and renames)."
        ),
        # Found by the nightly edit corpus (2026-12-14).
        fixed_by=(2340,),
        seed_tests=(
            "tests/test_sycl_overload_mangled_evidence.py",
            "tests/test_gcc_projection_spelled_facts.py",
            "tests/test_versioned_symbol_scheme.py",
            # Every lane against the same old-client run.
            "tests/test_reach_layout_lanes.py",
            "tests/test_pure_virtual_surface.py",
            "tests/test_used_by_reaches_types.py",
            "tests/test_asm_label_linkage.py",
            "tests/test_c_declaration_facts_by_lane.py",
            "tests/test_retained_symbol_versions.py",
        ),
        axes={
            "lane": ("binary", "dwarf", "gcc headers"),
            "fact": ("mangled params", "system typedef", "call trait", "rename count"),
        },
    ),
    BugClass(
        id="matching.symbol_join_drops_the_second_edit",
        invariant=(
            "A release that changes what a symbol holds and what it does not hold "
            "reports both: whatever re-mangles a function, an edit of its result, "
            "access, noexcept, static, inline, deletion or default arguments keeps "
            "the finding it has when the symbol stays. Two overloads that came and "
            "went are not one function."
        ),
        # Found by the generated pairs of edits (abiforge/model/pairs).
        fixed_by=(2435,),
        seed_tests=(
            "tests/test_replaced_declaration.py",
            "tests/test_api_pairs.py",
        ),
        public_surfaces=(),
        axes={
            "mangled edit": ("retyped", "added", "removed", "const"),
            "other edit": ("result", "access", "noexcept", "inline", "deleted"),
        },
    ),
    BugClass(
        id="corpus.pair_that_never_worked_before_the_edit",
        invariant=(
            "A generated cell blames an edit only for what the edit did: the "
            "consumer links and runs against the library it was built for, or "
            "the pair is refused with the reason. A library built with hidden "
            "visibility exports what its header declares, and an operator is "
            "not run where a flag removes the ground of its stated outcome."
        ),
        # Found by the nightly edit corpus on main (2026-12-26).
        fixed_by=(2446,),
        seed_tests=(
            "tests/test_edit_corpus_feasibility.py",
            "tests/test_edit_corpus_coverage.py",
        ),
        public_surfaces=(),
        axes={
            "flags": ("hidden", "packed", "short enums", "32 bits"),
            "consumer": ("same build", "other flags", "other compiler", "newer std"),
        },
    ),
)
