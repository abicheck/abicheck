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
"""Bug classes where evidence depth or incomplete collection changes a finding."""

from __future__ import annotations

from .bug_class_schema import BugClass, KnownGap

EVIDENCE_TIER_BUG_CLASSES: tuple[BugClass, ...] = (
    BugClass(
        id="evidence.richer_tier_raises_an_unchanged_fact",
        invariant=(
            "Supplying build data or sources may add facts or refine an opaque "
            "reading; it may not raise the verdict of an edit the weaker tier "
            "already read correctly, and it may not report a change in an "
            "entity the edit left alone. Each defect read an entity's identity "
            "through something the edit moves without changing it: a default "
            "argument's add/change/remove collapsed to one API_BREAK kind, a "
            "body fingerprint keyed on a lambda's source line or on the "
            "instantiations nested in a template, a gained export read as a "
            "remapping, and a GCC-only codegen flag replayed into a clang parse "
            "that then failed outright. Debug info resolving a surface is not a "
            "public-header surface either: it took over from the .pyi contract "
            "of an extension module and turned demoted internal churn BREAKING."
        ),
        fixed_by=(2258,),
        seed_tests=(
            "tests/test_source_default_argument_semantics.py",
            "tests/test_checkout_stable_hashing.py",
            "tests/test_template_body_hash_ignores_instantiations.py",
            "tests/test_l5_producer_coverage.py",
            "tests/test_codegen_only_flag_replay.py",
            "tests/test_changekind_decision_conformance.py",
            "tests/test_python_surface_scope_debug_info.py",
            "tests/test_python_stub_every_binary_format.py",
        ),
        axes={
            "edit": (
                "default argument",
                "moved lambda",
                "added instantiation",
                "outlined inline",
                "codegen flag",
            ),
            "evidence": ("{B}", "{B,D}", "{B,H}", "{B,H,BD}", "{B,H,S}"),
            "frontend": ("castxml", "clang"),
        },
    ),
    BugClass(
        id="evidence.derived_finding_keyed_on_one_tiers_kinds",
        invariant=(
            "A finding derived from per-library changes is decided by the fact "
            "behind them (which library exports the symbol on each side), not by "
            "the change kinds one evidence tier happens to give that fact. Adding "
            "headers or debug information renames the per-library change; the "
            "derived finding stays."
        ),
        # #896 widened the same detector from `changes` to
        # `out_of_surface_changes` and left the kind list that headers defeat.
        fixed_by=(896,),
        seed_tests=("tests/test_bundle_provider_move_evidence_matrix.py",),
        public_surfaces=("cli",),
        axes={
            "evidence": ("binary", "dwarf", "headers", "headers+dwarf"),
            "entity": ("C function", "C++ function", "variable"),
            "disposition": ("active", "out-of-surface", "suppressed"),
        },
    ),
    BugClass(
        id="evidence.sufficiency_ignores_a_second_source",
        invariant=(
            "Whether a signature is established is asked of every source that "
            "states it. A fact headers write to one field and DWARF to another is "
            "known when either holds it; two sides are comparable exactly when "
            "one source covers both, because each source is diffed only against "
            "itself. No source on a side, or no common source, stays unverified."
        ),
        # #842 required header-only `contract_attributes`, so every DWARF-only
        # library's imports read as having no real DWARF.
        fixed_by=(842,),
        seed_tests=("tests/test_bundle_signature_dwarf_conventions.py",),
        public_surfaces=("cli",),
        axes={
            "old_sources": ("none", "headers", "dwarf", "both"),
            "new_sources": ("none", "headers", "dwarf", "both"),
            "carrier": ("snapshot", "projection"),
        },
    ),
    BugClass(
        id="coverage.discovery_derived_completeness",
        invariant=(
            "Sufficiency for an *absence* claim is computed from the "
            "**expected** input set, never from what a discovery pass "
            "happened to find. Every declared input is accounted for by "
            "exactly one disposition -- scanned, missing, unreadable, "
            "unsupported, deliberately excluded, or not licensed -- and any "
            "of those gap states keeps the side insufficient, so a root that "
            "did not exist can never yield 'fully covered'. Sufficiency is "
            "answered per check (each check answering to its own evidence), "
            "not by one global tally. Establishment is then per finding: "
            "presence is established by observation, absence only by "
            "sufficiency, so a fold may claim 'introduced'/'resolved' only "
            "when the side whose *absence* it asserts is established, and an "
            "undecidable identity is reported as not-evaluated rather than "
            "dropped."
        ),
        fixed_by=(1141, 2273),
        seed_tests=(
            # Release export providers: only compared pairs were expected, so a
            # side with an unmatched library called its coverage complete.
            "tests/test_release_surface_unpaired_members.py",
            "tests/test_source_input_completeness.py",
            "tests/test_pattern_preprocessor_scan_coverage.py",
            "tests/test_preprocessor_probe_families.py",
            "tests/test_source_graph_build.py",
            "tests/test_source_replay_validation.py",
            "tests/test_sycl_source_replay.py",
            "tests/test_sycl_icpx.py",
        ),
        axes={
            "disposition": (
                "selected",
                "scanned",
                "missing",
                "unreadable",
                "unsupported",
                "excluded",
                "not_licensed",
            ),
            "check": (
                "pattern_escalation",
                "macro_divergence",
                "header_leak",
                "source_removal",
                "source_symbol_mapping",
            ),
            "probe_family": ("macro", "header"),
            "source_collection": (
                "empty-confirmed",
                "partial",
                "failed",
                "unsupported",
            ),
            "input_failure_mode": (
                "missing_root",
                "unreadable_file",
                "unenumerable_directory",
                "unexaminable_candidate",
                "unstattable_candidate",
                "unsupported_node",
            ),
            "fold_state": (
                "persistent",
                "introduced",
                "resolved",
                "not_evaluated",
            ),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "A file the classifier cannot *examine* must be told apart "
                    "from a file that was never evidence: a two-state "
                    "scannable/not-scannable predicate collapses them, and the "
                    "unreadable one then vanishes from the account instead of "
                    "registering as a gap. The lexical pattern scan's sufficiency is "
                    "per *check*, "
                    "but its one check shares a single expected-input set: a "
                    "gap in any declared root makes every PatternKind's "
                    "absence unestablished, since a lexical scan cannot say "
                    "which kind an unread file would have contained. A finer "
                    "per-kind answer would need per-kind input attribution "
                    "the scanner does not have."
                ),
                reference="abicheck/workflows/pattern_preprocessor_scan.py",
                canary_test=None,
            ),
        ),
    ),
    BugClass(
        id="observability.declared_value_misses_observed_emission",
        invariant=(
            "If the compare path emits kind K for a run with evidence "
            "configuration C on platform P, then K's observable_at for P's "
            "condition observes C. Emission proves observability, so a "
            "declared value that does not cover an observed emission is "
            "wrong, whichever way it errs: an ELF condition on a kind the "
            "Mach-O and PE runs emit, or a {B,D}/{B,H} requirement on a kind a "
            "binary-only run emits through the ordinary diff. The oracle is "
            "the emission itself, never the declaration table."
        ),
        fixed_by=(2072,),
        seed_tests=(
            "tests/test_observable_at_matches_emission.py",
            # The ELF visibility input: a localized header-declared function is
            # emitted at binary depth, so FUNC_VISIBILITY_CHANGED is observable at {B} on ELF.
            "tests/test_abi_edit_corpus_matrix.py",
        ),
        public_surfaces=("abicheck.checker.compare",),
        axes={
            "platform": ("elf", "pe", "macho"),
            "evidence": ("export-table-only {B}", "header-backed {B,H}"),
        },
    ),
    BugClass(
        id="extraction.backend_fact_family_parity",
        invariant=(
            "Both header backends recover missing facts from compiler evidence, "
            "including typeof pointer kinds, and use the model's layout units. "
            "Clang sizes records from its own "
            "-fdump-record-layouts when DWARF has only a declaration stub -- C "
            "records, empty records, empty bases and the members of an unnamed "
            "member aggregate included, a virtual base never in base_offsets -- "
            "records an explicitly instantiated class template as its own X<Args> "
            "record, records a field declared through an alias template by its "
            "target, and a leak path written as a partial scope (detail::Impl) "
            "reaches the changed record through C++ name lookup, never a spelling "
            "match; castxml stores base offsets in bits, as DWARF and clang do. "
            "Every size and offset either backend reports equals sizeof/offsetof "
            "of a compiled program, and for every library-owned record of every "
            "catalog case the backends agree except for tracked naming limits."
        ),
        fixed_by=(1918, 2424),
        seed_tests=(
            "tests/test_clang_record_layout_dump.py",
            "tests/test_gcc_projection_spelled_facts.py",
            "tests/test_dumper_layout_backfill.py",
            "tests/test_family_f8_target_parity.py",
            "tests/test_family_f8_catalog_backend_parity.py",
            "tests/test_clang_variable_access_parity.py",
            "tests/test_native_gcc_concept_constraints.py",
            "tests/test_overload_ambiguity_symbol_variants.py",
            "tests/test_noexcept_header_backends.py",
            "tests/test_noexcept_final_overrides.py",
            "tests/test_parameter_interactions.py",
            "tests/test_castxml_clang_semantics_join.py",
            "tests/test_castxml_friend_templates.py",
            "tests/test_conditional_explicit_evidence.py",
            "tests/test_public_macro_constants.py",
            "tests/test_public_macro_values.py",
            "tests/test_c_macro_over_enumerator.py",
            "tests/test_clang_deleted_transport.py",
            "tests/test_clang_stdlib_selection.py",
            "tests/test_clang_i386_transport.py",
            "tests/test_clang_call_matrix.py",
            "tests/test_abiforge_c_abi_l2.py",
            "tests/test_inline_namespace_facts.py",
            "tests/test_member_class_of_specialization.py",
        ),
        public_surfaces=("cli", "python-api"),
        axes={
            "frontend": ("castxml", "clang"),
            "language": ("c", "c++"),
            "record_shape": (
                "plain",
                "polymorphic",
                "derived",
                "explicit_instantiation",
                "bitfield",
                "empty",
                "empty_base",
                "virtual_base",
                "anonymous_member",
                "c_typedef_struct",
            ),
            "leak_path": ("inheritance", "by_value_field", "vtable"),
        },
        known_gaps=(
            KnownGap(
                description=(
                    "A record sizeof cannot name (private nested, unnamed) still "
                    "depends on DWARF."
                ),
                reference="docs/contribute/known-gaps.md",
            ),
        ),
    ),
)
