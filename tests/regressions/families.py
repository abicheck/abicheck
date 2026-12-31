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

"""Defect families: the second level of the bug-class registry.

See ``docs/contribute/plans/defect-family-harnesses.md``. The September 2026
fix history showed the registry growing by one narrowly named class per fix,
while the next escape was a sibling of an already registered mechanism at a
different site. A *family* groups those classes under one shared invariant
and one harness that enumerates its sites mechanically, so the next sibling
is caught by the harness instead of by the next field report.

Every ``BugClass.id`` must be assigned to exactly one family here
(``tests/test_regressions_families.py`` enforces exhaustiveness and rejects
stale ids). A class that fits no family goes to ``OTHER`` with a reason; a
growing ``OTHER`` bucket is the signal that a new family is needed.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Family:
    """One defect family and the harness that generalizes it."""

    key: str
    title: str
    invariant: str
    #: Test modules implementing the family harness. Empty only for a family
    #: whose harness is still planned — ``planned_reason`` must then say so.
    harness_tests: tuple[str, ...]
    planned_reason: str = ""


FAMILIES: dict[str, Family] = {
    f.key: f
    for f in (
        Family(
            key="F1",
            title="Unknown is not a value",
            invariant=(
                "Removing, failing or truncating any evidence input never makes "
                "the result cleaner, never adds a BREAKING finding, and never "
                "raises assurance."
            ),
            harness_tests=(
                "tests/test_l2_pointer_layout.py",
                # A stored default from before the reader observed the fact.
                "tests/test_destructor_noexcept_migration.py",
                "tests/test_unmeasured_template_and_anonymous_members.py",
                "tests/test_l2_pointer_layout_integration.py",
                "tests/test_layout_build_config_unverified.py",
                # A layout that fits packed and natural alike decides neither.
                "tests/test_record_packing_proof.py",
                "tests/test_layout_build_config_unverified_integration.py",
                "tests/test_sycl_aspect_layout.py",
                "tests/test_family_f1_evidence_ablation.py",
                "tests/test_family_f1_wire_ablation.py",
                "tests/test_corrupt_input_matrix.py",
                "tests/test_export_loss_binding_unit.py",
                "tests/test_dwarf_unknown_triviality.py",
                "tests/test_clang_type_evidence.py",
                "tests/test_pdb_parse_all_lifecycle.py",
                "tests/test_pdb_truncation_exhaustive.py",
                "tests/test_disposition_transitions.py",
                "tests/test_state_guards_phase5.py",
                "tests/test_header_extraction_limitations.py",
                "tests/test_l2_observations.py",
                "tests/test_public_header_identifiers.py",
                "tests/test_abiforge_sycl_campaigns.py",
                "tests/test_oneapi_header_coverage.py",
                # Signature evidence sources per side, exhaustive.
                "tests/test_bundle_signature_dwarf_conventions.py",
                "tests/test_source_replay_validation.py",
                "tests/test_sycl_source_replay.py",
                # The language of a header neither release declares.
                "tests/test_common_header_language.py",
            ),
        ),
        Family(
            key="F2",
            title="Route parity",
            invariant=(
                "The same semantic request yields the same normalized report "
                "through every route (CLI, typed API, scalar vs release member, "
                "stored vs live operand, dry run vs execution)."
            ),
            harness_tests=(
                "tests/test_diff_types_bases_fact_status.py",
                "tests/test_family_f2_route_parity.py",
                "tests/test_abiforge_public_dump_scope.py",
                # Typed dump() and the CLI dump attach the same header graph, so
                # graph-derived kinds agree across the two routes.
                "tests/test_typed_cli_header_graph_parity.py",
                "tests/test_no_shared_mutation.py",
                "tests/test_family_f2_live_route_matrix.py",
                "tests/test_family_f2_release_member_parity.py",
                "tests/test_metamorphic_snapshot_relations.py",
                "tests/test_metamorphic_source_relations.py",
                "tests/test_live_stored_census_parity.py",
                # Stored-vs-live release member pairing against the live/live
                # CLI run, over member naming x capture route.
                "tests/test_cli_compare_stored_versioned_member_pairing.py",
                # Operand form x corpus pair differential against live/live.
                "tests/test_stored_operand_release_differential.py",
                # A stored dump and the same binary live are one input for
                # ADR-090's identical-pair exemption (stored/live/older cells).
                "tests/test_unconfirmed_binary_identity.py",
                # The whole scalar report, live vs stored operand, over
                # generated pairs (finding order included).
                "tests/test_live_stored_operand_property.py",
                # Evidence tier x moved entity, for a release-derived finding.
                "tests/test_bundle_provider_move_evidence_matrix.py",
                # Release-level finding source x output format.
                "tests/unit/report/test_release_global_findings_every_format.py",
                # Live files and stored snapshots of deleted files agree on a
                # C++ artifact export only one side describes.
                "tests/test_cxx_artifact_export_pairing.py",
                # Dump route x section x stored age for a Mach-O export's kind.
                "tests/test_macho_data_exports_are_variables.py",
            ),
        ),
        Family(
            key="F3",
            title="Identity is semantic",
            invariant=(
                "Identity keys are invariant under environment transforms "
                "(checkout location, symlinks, hash seed, input order, platform "
                "decoration) and distinct entities stay distinct."
            ),
            harness_tests=(
                "tests/test_family_f3_identity.py",
                "tests/test_graph_source_roots.py",
                # Spellings, link orders and templates that name one entity.
                "tests/test_conflicting_debug_records.py",
                "tests/test_template_renames.py",
                "tests/test_record_homonym_removal.py",
                "tests/unit/report/test_review_group_order.py",
                # Root type identity: generated spellings, one edit or two.
                "tests/test_root_type_matching.py",
                "tests/test_graph_reconcile_specializations.py",
                "tests/test_sycl_kernel_requirements.py",
                "tests/test_static_archive_no_baseline.py",
                "tests/test_pack_index_method_replacements.py",
                "tests/test_member_pointer_base_adjustment.py",
                "tests/test_member_pointer_reference_aliases.py",
                "tests/test_member_pointer_qualifier_aliases.py",
                "tests/test_pointer_valued_member_fields.py",
                "tests/test_pointer_valued_member_field_schedule.py",
                "tests/test_pe_header_export_join.py",
                "tests/test_dedup_exact_identity_key.py",
                "tests/test_checkout_stable_hashing.py",
                "tests/test_record_fingerprint_per_tu.py",
                "tests/test_structured_bindings.py",
                "tests/test_call_graph_extra.py",
            ),
        ),
        Family(
            key="F4",
            title="Structure over spelling",
            invariant=(
                "No finding's severity rests only on a name, suffix or directory "
                "heuristic without a structural fact confirming or vetoing it."
            ),
            harness_tests=(
                "tests/test_const_object_initializer.py",
                "tests/test_family_f4_heuristics.py",
                "tests/test_call_axis_shadow.py",
                "tests/test_castxml_deleted_methods.py",
                "tests/test_state_guards_phase5.py",
                "tests/test_clang_type_evidence.py",
                "tests/test_concept_scan_elif0.py",
                "tests/test_shared_c_lexer.py",
                "tests/test_source_replay_validation.py",
                "tests/test_callable_aliases.py",
                "tests/test_noexcept_header_backends.py",
                "tests/test_sycl_spirv_builtin_storage.py",
                "tests/test_inline_reach.py",
                "tests/test_inline_reach_internal_contract_integration.py",
            ),
            planned_reason="",
        ),
        Family(
            key="F5",
            title="Optimization equals reference",
            invariant=(
                "Every cache, memo, fast path, narrowing and parallel fan-out "
                "produces output identical to the unoptimized serial run."
            ),
            harness_tests=(
                "tests/test_export_existence_reconciliation.py",
                "tests/test_family_f5_optimization_reference.py",
                "tests/test_family_f5_derived_ast_sharing.py",
                "tests/test_dump_cache_single_tier.py",
                "tests/test_family_f5_packed_type_graph.py",
                "tests/test_surface_metrics_fan_in_index.py",
                "tests/test_header_dir_expansion_canonical_order.py",
                "tests/test_memo_stats_across_clear.py",
                # A memo over a header's text or a compiler probe answers for the
                # file as it is now: a rewrite within one process returns what an
                # uncached scan would (test_file_memo_witness.py).
                "tests/test_file_memo_witness.py",
                # Search-root input x kind of root no key may digest: such a
                # dump runs uncached, so it equals the uncached reference.
                "tests/test_cache_tree_bounds.py",
            ),
        ),
        Family(
            key="F6",
            title="Compatible real-library pair has no break",
            invariant=(
                "A known-compatible real release pair produces no BREAKING or "
                "API_BREAK finding."
            ),
            harness_tests=(
                "tests/test_family_f6_corpus.py",
                "tests/test_rebuild_toolchain_drift_integration.py",
                "tests/test_toolchain_rebuild_drift.py",
            ),
            planned_reason="",
        ),
        Family(
            key="F7",
            title="Test and harness integrity",
            invariant=(
                "A test proves the path it claims actually ran, its oracle is "
                "independent of the implementation, and fixtures cannot build "
                "states the types forbid."
            ),
            harness_tests=(
                "tests/test_regressions_families.py",
                "tests/test_family_f7_mutant_replay.py",
                "tests/test_conftest_cache_isolation.py",
                # A corpus expectation that depends on a producer's DWARF fact is
                # checked against each installed producer, read with readelf.
                "tests/test_producer_dw_at_deleted.py",
                # A corpus expectation for a visibility-dependent export is read
                # against the dynamic symbol table of each variant's build.
                "tests/test_namesake_expectation.py",
                "tests/test_abiforge_abi3_wheels.py",
            ),
        ),
        Family(
            key="F8",
            title="Target and toolchain parity",
            invariant=(
                "The same sources and headers built or dumped for another target, "
                "or through another toolchain's install layout, parse and yield "
                "the same declaration surface and the same artifact facts; "
                "target-specific evidence may add facts, never remove or "
                "relocate the library's own."
            ),
            harness_tests=(
                "tests/test_family_f8_target_parity.py",
                "tests/test_family_f8_symbol_rule_parity.py",
                # Two readers spell one anonymous member differently (PDB
                # <unnamed-tag>, header Outer::<unnamed-type-u>): the same member
                # must not read as a type change across readers.
                "tests/test_anonymous_member_spelling.py",
                # A headerless PE dump names a MinGW C++ export by its PE
                # mangling, as the other PE route does (not extern "C").
                "tests/test_pe_noheader_export_identity.py",
                # A per-architecture ABI baseline: a version node at the target's
                # baseline raises no floor (test_version_floor_new_provider.py).
                "tests/test_version_floor_new_provider.py",
                "tests/test_family_f8_catalog_backend_parity.py",
                # The Mach-O layout detectors against the ELF pair of the same
                # logical change, in both fixup encodings, with seeded mutants.
                "tests/test_family_f8_macho_layout.py",
                # Each header backend reports a change's declared ChangeKinds
                # (Clang, CastXML; native GCC in the native-gcc CI job).
                "tests/test_header_backend_parity_regressions.py",
                "tests/test_conditional_explicit_evidence.py",
                "tests/test_public_macro_constants.py",
                "tests/test_public_macro_values.py",
                "tests/test_c_macro_over_enumerator.py",
                "tests/test_clang_deleted_transport.py",
                "tests/test_clang_stdlib_selection.py",
                "tests/test_clang_i386_transport.py",
                "tests/test_clang_call_matrix.py",
                "tests/test_abiforge_c_abi_l2.py",
                "tests/test_deduction_guides_cli.py",
                "tests/test_castxml_native_template_evidence.py",
                "tests/test_castxml_friend_templates.py",
                "tests/test_native_gcc_parity_regressions.py",
                # ELF vs PE (MSVC ABI) vs Mach-O cross-builds of one source,
                # compared through the CLI with -H under both header backends.
                "tests/test_pe_macho_header_binding_integration.py",
                # The same toolchain answering slowly records the same facts.
                "tests/test_tool_probe_hang_guard.py",
                # castxml's derived data size against each target's compilers.
                "tests/test_castxml_data_size_integration.py",
                # The clang builtin-ABI probe measures the parse's own target
                # (-m32 reaches it) and tolerates an ILP32 builtin set.
                "tests/unit/extract/test_clang_builtin_probe_options.py",
                # The same probe through the public dump of a real -m32 parse.
                "tests/test_clang_builtin_probe_m32.py",
                # The va_list parameter is recognised on a pointer-valued target
                # (-m32) by the name the parse keeps, not only the x86-64 spelling.
                "tests/test_clang_param_va_list.py",
                # The time64 detector reads a typedef chain in either backend's
                # spelling (clang chains, gcc flattens), to one finding.
                "tests/test_time64_typedef_chain.py",
            ),
        ),
        Family(
            key="F9",
            title="Host-interpreter parity",
            invariant=(
                "abicheck produces the same persisted tokens and the same "
                "thread isolation on every supported Python, GIL and "
                "free-threaded alike; behavior that newer interpreters change "
                "(how json encodes str subclasses, whether a thread inherits "
                "its parent's context) is pinned against a declared oracle, "
                "not a same-interpreter round trip."
            ),
            harness_tests=(
                "tests/test_str_enum_serialized_token.py",
                "tests/test_ast_memo_slot_thread_context.py",
                "tests/test_snapshot_byte_reproducibility.py",
                "tests/test_demangle_host_locale_independence.py",
            ),
        ),
        Family(
            key="F10",
            title="Process lifecycle on failure paths",
            invariant=(
                "After an owner fails or is interrupted, no child process it started "
                "outlives it and no shared budget slot stays held; a successful owner "
                "is never cancelled. The interpreter joins pool workers at exit, so an "
                "abandoned child delays the whole process, not only the failing call."
            ),
            harness_tests=(
                "tests/test_cancel_token.py",
                "tests/test_header_graph_prefetch.py",
            ),
        ),
        Family(
            key="F21",
            title="An edit reads as its own kind on every evidence lane",
            invariant=(
                "One source edit is reported with the change kind the catalog "
                "names for it whichever evidence lane observed it (binary "
                "symbols, DWARF, castxml or clang headers): a parameter-list "
                "change is func_params_changed, a removed virtual's lost slot is "
                "func_virtual_removed, never only the removal and addition of "
                "the mangled names the edit produced."
            ),
            harness_tests=(),
            planned_reason=(
                "The harness is the generated ABI edit corpus (PR #1958: each "
                "edit operator run through every evidence lane and reconciled "
                "against the edit's own expected kinds), which lands separately; "
                "until then the seed tests of each class carry the lanes."
            ),
        ),
        Family(
            key="F11",
            title="Measurement judges what it claims to measure",
            invariant=(
                "A budget or gate on a sampled quantity judges the quantity its name "
                "and documentation claim: a process tree's footprint is the sum of "
                "proportional set sizes, not a sum of resident sizes that counts "
                "shared pages once per process."
            ),
            harness_tests=(),
            planned_reason=(
                "One class so far; revisit when a second class has a budget read off "
                "the wrong sampled quantity and the two share one mechanism."
            ),
        ),
        Family(
            key="F12",
            title="Argv replay and public-root probe read the same operands",
            invariant=(
                "Every spelling a compiler driver accepts for one include-search "
                "operand is read by every consumer of the compile unit: the "
                "public-root probe reads each CL-mode spelling. Replay parity with "
                "the probe is tracked as the remaining gap in known-gaps.md, not "
                "yet met."
            ),
            harness_tests=(),
            planned_reason=(
                "One class so far; revisit when a second class has a consumer "
                "that reads a driver's option spellings differently from the "
                "replay, and the two share one mechanism."
            ),
        ),
        Family(
            key="F13",
            title="Build inputs route to their own units",
            invariant=(
                "Every source operand a build input names becomes exactly one "
                "compile unit owned by that operand, and a link with no source "
                "operand compiles nothing: no operand is dropped, and no link "
                "object is taken for a source, by collapsing a record onto its "
                "first operand."
            ),
            harness_tests=(),
            planned_reason=(
                "One class so far, pinned by its own seed test; revisit when a "
                "second build-input adapter (Bazel, Ninja, make) collapses operands "
                "the same way and a shared operand-shape harness can enumerate them."
            ),
        ),
        Family(
            key="F17",
            title="Header parse uses the dialect the binary was built with",
            invariant=(
                "A header parse of a library with no build data takes its C++ "
                "standard and target flags from the binary's own build record, so "
                "a declaration that needs the dialect the library was compiled "
                "with parses, and a caller's explicit choice still wins."
            ),
            harness_tests=(),
            planned_reason=(
                "One class so far; revisit when a second build fact read from the "
                "binary (for example a sanitizer or a libc selection) feeds the same "
                "header parse and the two share one mechanism."
            ),
        ),
        Family(
            key="F15",
            title="castxml type nodes keep the spelling that tells two types apart",
            invariant=(
                "A castxml type node (a vector's element type, a function type's "
                "declarator) resolves to the spelling clang gives for the same "
                "declaration and never collapses to an opaque tag, so a header "
                "comparison sees the change."
            ),
            harness_tests=(
                "tests/test_type_spelling_differential_matrix.py",
                "tests/test_parameter_interactions.py",
                "tests/test_callable_aliases.py",
                "tests/test_pack_index_array_returns.py",
                "tests/test_pack_index_overload_returns.py",
            ),
            planned_reason="",
        ),
        Family(
            key="F14",
            title="DWARF extraction keeps the attribute that makes a declaration",
            invariant=(
                "A DWARF entity keeps every attribute its identity rests on, "
                "not just its shape: a vector keeps DW_AT_GNU_vector (never the "
                "plain T[] spelling), an array keeps each dimension's bound "
                "(char[8] -> char[6] is a member type change at any record "
                "size), and a function defined outside its class or namespace "
                "keeps the declaration DW_AT_specification names (its name, "
                "scope and this-qualifiers), so a DWARF-only comparison reports "
                "the same change kind the header lane does."
            ),
            harness_tests=(
                "tests/test_type_spelling_differential_matrix.py",
                "tests/test_dwarf_array_extents.py",
                "tests/test_dwarf_member_functions.py",
                "tests/test_castxml_alignment_placement.py",
            ),
            planned_reason="",
        ),
        Family(
            key="F16",
            title="Human output stays within its display budget",
            invariant=(
                "A bounded human rendering (Markdown report, review digest, "
                "compact summary) stays within a fixed size however many "
                "non-gating findings the run carries, budgets each group it "
                "caps independently, and states every population it cut with "
                "its full count; machine formats keep every finding."
            ),
            harness_tests=("tests/unit/report/test_markdown_report_budget.py",),
        ),
        Family(
            key="F18",
            title="A publish never exposes a half-written package",
            invariant=(
                "Whatever happens to a publish -- a failed check, an "
                "interruption at any write, a concurrent writer, or a "
                "successful republish under the same ids -- readers see either "
                "the previous package or the new one, whole; no file a live "
                "manifest names is ever rewritten in place."
            ),
            harness_tests=("tests/test_package_immutable_publication.py",),
        ),
        Family(
            key="F19",
            title="The Action's trust boundary is executed, not read",
            invariant=(
                "A hostile or careless value crossing into the Action -- an "
                "input that reaches a shell or workflow command, a build "
                "command run for the user -- cannot run as the Action's own "
                "code, forge a workflow command or result, or reach what the "
                "gate compares or a later step's environment; each property "
                "is shown by executing the step against that value, never by "
                "reading the step's text."
            ),
            harness_tests=(
                "tests/test_action_run_sh_injection.py",
                "tests/test_action_delta_base_build.py",
                "tests/test_action_run_sh_file_fingerprint.py",
            ),
        ),
        Family(
            key="F20",
            title="A declaration covers every emission it is paired with",
            invariant=(
                "If the compare path emits a change kind for a run with evidence "
                "configuration C on platform P, that kind's declared observability "
                "for P observes C. Emission proves observability, so no declaration "
                "may leave out a configuration in which the detector was seen to "
                "fire, and none may claim a platform the detector never fired on."
            ),
            harness_tests=("tests/test_observable_at_matches_emission.py",),
        ),
        Family(
            key="F22",
            title="A source-only break at binary depth is disclosed, never clean",
            invariant=(
                "When the evidence carries no header or source fact, a break "
                "that only the source contract makes (a consumer that no longer "
                "compiles, with the binary still loading) is judged correct only "
                "as a COMPATIBLE_WITH_RISK whose downgrade ADR-084 discloses for "
                "that kind and subject. Any other verdict for it is a false clean, "
                "and a disclosed downgrade is never a clean verdict against an "
                "observed source break."
            ),
            harness_tests=("tests/test_abiforge_binary_gate.py",),
        ),
        Family(
            key="F23",
            title="An Action and its isolated workers share an install",
            invariant=(
                "The interpreter selected for a composite Action can import "
                "the installed package in isolated mode, regardless of the "
                "runner's pip user setting or which CLI appears on PATH."
            ),
            harness_tests=("tests/test_compare_clients.py",),
        ),
        Family(
            key="F24",
            title="One client failure has one verdict",
            invariant=(
                "Edits that make an already-built client fail the same way get "
                "the same verdict, whichever declaration carries the changed type."
            ),
            harness_tests=("tests/unit/compare/test_enum_underlying_size.py",),
        ),
        Family(
            key="OTHER",
            title="CI, tooling, storage and trust-boundary surfaces",
            invariant=(
                "No shared generalized harness; each class keeps its own seed tests."
            ),
            harness_tests=(),
            planned_reason=(
                "Heterogeneous CI/shell/storage/report-rendering mechanisms; "
                "revisit when three or more classes share one mechanism."
            ),
        ),
    )
}


_F1 = (
    # DWARF-only libraries read as lacking the convention DWARF records.
    "evidence.sufficiency_ignores_a_second_source",
    "compare.unprovable_state_reported_as_transition",
    "extraction.language_guessed_per_side",
    "report.unrecognized_status_shown_as_a_known_one",
    "lifecycle.repeated_narrowing_pass_intersects_instead_of_unions",
    "lifecycle.done_flag_set_before_the_work_it_guards",
    "platform.pdb_fieldlist_continuation_lost",
    "storage.wire_extension_dropped_or_refused",
    "compare.blocked_section_hides_presence",
    "scoping.dependency_internals_in_contract",
    "classification.non_entity_finding_feeds_contract_coverage",
    "detector.selector_axis_unstamped",
    "detector.removal_from_header_enumeration",
    "detector.undeclared_export_shrink_silent",
    "evidence.unread_producer_read_as_confirmed_absence",
    "evidence.depth_projection_drops_lower_layer_detector_input",
    "evidence.depth_projection_diverges_from_shallow_dump",
    "evidence.container_presence_read_as_evidence_content",
    "evidence.silent_degradation_to_clean_verdict",
    "evidence.header_observable_fact_compared_only_from_debug_info",
    "evidence.export_presence_as_declaration_presence",
    "evidence.richer_model_hides_weaker_observation",
    "evidence.operand_shape_silently_unresolved",
    "evidence.surface_membership_asymmetry",
    "evidence.export_fact_join_disagreement",
    "status.container_existence_taken_for_completed_work",
    "report.unobserved_population_counted_as_observed",
    "report.unestablished_result_reads_as_success",
    "storage.legacy_availability_collapse",
    "storage.cross_generation_spelling_drift",
    "storage.stored_default_read_as_observed_after_reader_learned_it",
    "storage.short_decode_mistaken_for_complete_decode",
    "classification.two_agreeing_sources_read_as_unknown",
    "classification.default_branch_asserts_more_than_inputs",
    "detector.diff_confirmation_precondition",
    "coverage.discovery_derived_completeness",
    "guard.absent_capability_vs_real_failure",
    "registry.kind_completeness",
    "evidence.optional_layer_prerequisite_for_a_stated_fact",
    # An empty `ElfSymbol.version` stood for both "base-bound" and "no version".
    "evidence.distinct_encoded_states_collapsed_to_one_value",
    # A location expression with no exact offset was read as a plausible value.
    "evidence.malformed_input_yields_value",
)
_F2 = (
    # `bundle_provider_changed` paired the kinds a headerless diff emits only.
    "evidence.derived_finding_keyed_on_one_tiers_kinds",
    # The header-free Mach-O route held vtables and typeinfo as functions.
    "extract.export_kind_depends_on_dump_route",
    "compare.export_listed_on_both_sides_read_as_changed",
    "classification.recovered_fact_overrides_decided_one",
    "lifecycle.view_annotation_written_onto_a_shared_finding",
    "report.cross_producer_disagreement_on_one_symbol",
    # The L2 header pass and the L5 pass derived different fact families
    # from the same AST.
    "evidence.producer_drops_facts_its_input_holds",
    # Member check and release reconciliation disagreed on one obligation.
    "evidence.narrowed_conclusion_not_carried_across_cardinality",
    # The CLI and `dumper.dump` hybrid routes disagreed on the parse-time
    # dependency skip.
    "extraction.recorded_scope_matches_parse_skip",
    # L4's default extractor was castxml on the typed path but clang via the
    # `dump` CLI's re-embed, so the same C tree's macros reached one route only.
    "extraction.default_extractor_lacks_the_promised_fact_family",
    "serialization.persisted_field_not_decoded",
    "cardinality.member_request_drops_scalar_field",
    "config.front_end_default_divergence",
    # `consumers.required_symbols` was resolved and refused on the CLI only;
    # the typed `config_overrides` spelling now goes through the same owners.
    "config.key_resolved_on_one_route_only",
    "config.propagation_completeness",
    "config.option_dropped_at_a_dispatch_branch",
    "config.sided_shared_input_dropped",
    "config.command_specific_discovery",
    "evidence.entry_point_skips_extraction_record",
    "evidence.stored_snapshot_rederivation",
    "report.finding_entry_builder_parity",
    "report.release_level_finding_absent_from_a_format",
    "report.scalar_release_projection_drift",
    "report.refusal_reaches_only_the_primary_output",
    "cli_surface.capability_guard_diverged_from_pipeline",
    "cli_surface.copied_option_table_went_stale",
    "cli_surface.name_independent_dispatch_undone_downstream",
    "cli.default_format_unreachable_operand",
    "release.cartesian_product_contract",
    "gate.per_member_axis_fold",
    # Two exit ladders spelled the dominant-axis order out separately.
    "gate.dominant_axis_precedence_drift",
    "gating.consumer_scope_enrichment",
    "scoping.declaration_kind_forwarded_unfiltered",
    "scoping.aggregate_view_starvation",
    "adapter.duck_typed_view_attribute_drift",
    "api.positional_slot_rebinding",
    "evidence.compare_dump_inline_routing_parity",
    # A release member and its scalar pair disagreed when a header existed on one
    # side only; H2's asymmetric-header cell pins the route parity.
    "evidence.per_side_operand_divergence",
    "evidence.stored_live_route_member_divergence",
    # A one-sided member no reader can open read as unmatched on the release
    # routes while the same file paired read as failed.
    "evidence.unreadable_one_sided_member",
)
_F3 = (
    "identity.per_use_ast_state_hashed_as_definition",
    "identity.first_definition_of_a_tag_wins",
    "identity.template_switch_read_as_rename",
    "identity.record_removal_hidden_by_homonym",
    "identity.report_order_follows_checkout_path",
    "classification.redundancy_absorbs_independent_edit",
    "classification.method_qualifier_replacement_identity",
    "classification.member_pointer_base_layout_impact_identity",
    "compare.glibcxx_dual_abi_flip_below_churn_threshold",
    "storage.digest_answers_the_wrong_question",
    "config.location_dependent_fingerprint",
    "extract.aggregate_layout_header_attribution",
    "identity.edge_matched_on_coarse_key",
    "identity.environment_taint",
    "identity.name_and_referent_compared_as_one",
    "identity.pe_x86_c_decoration_alias",
    "extraction.pe_header_declaration_unjoined_from_msvc_export",
    "identity.platform_decorated_mangled_name",
    "identity.release_edge_keyed_on_side_summary",
    "identity.second_node_key_scheme",
    "identity.same_kind_dedup_key_drops_identity_fact",
    "identity.special_member_variant_family",
    "matching.dedup_key_soundness",
    "evidence.backfill_bare_name_match",
    "identity.type_index_bare_name_collision",
    "extraction.macho_mangled_identity_normalization",
    "extraction.macho_export_index_double_strip",
    "classification.one_spelling_of_a_path_treated_as_its_identity",
    "comparability.incidental_ordering_treated_as_contract",
    "tooling.platform_dependent_path_key",
    "templates.parameter_template_args_read_as_family_membership",
    "identity.header_declaration_retype_read_as_removal",
    "identity.benign_duplicate_declaration_key",
    "identity.surface_metric_counts_redeclarations",
    "identity.inline_body_includes_diagnostic_only_binding_attributes",
    "identity.local_binding_pack_operand_matched_by_spelling",
    "graph.dependent_lambda_call_targets_capture",
    "graph.pack_init_capture_appears_as_external_reference",
    "extraction.vtt_entry_target_reduced_to_size",
)
_F4 = (
    "extraction.castxml_deleted_declaration_omitted",
    "sycl.spirv_builtin_storage_class_read_as_type_change",
    "scanner.dead_preprocessor_branch_read_as_live",
    "scanner.delimiter_inside_a_literal_counted_as_structure",
    "extraction.exception_expression_qualifier_boundaries",
    "classification.name_shape_as_contract_membership",
    # The `detail` segment decided membership of an export a public inline
    # body references; the structural fact is the body's reach.
    "scoping.internal_export_reached_from_public_inline_body",
    "classification.declaration_existence_as_export_obligation",
    "evidence.provenance_requires_exports_for_implicit_functions",
    "classification.demotion_applied_beyond_its_justification",
    "classification.source_only_change_scored_as_binary_break",
    "evidence.spelling_used_as_a_semantic_model",
    "evidence.spelling_matcher_same_offset_underreport",
    "policy.public_surface_reachability",
    "policy.tu_local_entity_counted_as_internal_dependency",
    "extraction.function_local_declaration_leaks_into_surface",
    "extraction.implicit_declaration_leaks_into_surface",
    "extraction.implicit_language_rule_read_off_one_explicit_key",
    "extraction.language_mode_export_evidence",
    "extraction.ast_wrapper_chain_traversal",
    "extraction.target_flag_dropped_from_header_parse",
    "guard.proxy_predicate_overshoots_justification",
    "evidence.linker_reserved_export_symbols",
)
_F5 = tuple(
    [
        "perf.a_whole_document_retained_for_a_narrow_projection",
        "perf.admission_commits_the_whole_probed_budget",
        "perf.bounded_cache_budget_omits_what_it_retains",
        "perf.cache_fast_path_bypasses_shared_coordination",
        "perf.derived_cache_must_match_what_recomputing_would_give",
        "cache.computed_output_keyed_without_code_identity",
        "perf.memo_store_choice_changes_its_counted_history",
        "perf.enumerable_value_space_allocated_per_occurrence",
        "perf.evidence_released_before_its_consumer_runs",
        "perf.fixed_layout_fast_path_field_decoding",
        "perf.narrowed_computation_must_equal_the_unnarrowed_answer",
        "perf.optimization_wired_to_one_of_several_equivalent_paths",
        "perf.per_symbol_dto_carries_a_per_instance_dict",
        "perf.pattern_compiled_before_the_filter_that_discards_it",
        "perf.pure_content_digest_recomputed_per_consumer",
        "perf.retention_decided_by_one_switch_not_by_consumers",
        "perf.retained_per_member_state_kept_in_its_working_form",
        "perf.reuse_key_normalizes_an_ordered_input",
        "cache.canonical_form_check_uses_a_different_order_than_the_producer",
        "perf.proof_computed_on_every_input_but_read_on_few",
        "perf.shared_projection_read_as_an_owned_copy",
        "perf.shared_resource_gate_keyed_on_a_per_caller_value",
        "caching.duck_typed_key_attribute_default",
        "perf.streaming_producer_joined_at_the_encoder",
        "cache.bookkeeping_describes_a_different_set_than_it_retains",
        "concurrency.compound_cache_operation_under_fan_out",
        "concurrency.gc_census_beside_live_thread",
        "concurrency.forked_child_unbounded_reap",
        "concurrency.caller_local_answer_published_to_shared_acquisition",
        "concurrency.wait_cycle_across_shared_slots",
        "serialization.pure_projection_mutates_its_own_input",
        "serialization.whole_document_materialised_to_write_it",
        "cache.hit_identity_follows_the_requested_path",
        "cache.key_identity_must_equal_parse_input_content",
        "cache.key_input_walk_without_a_bound",
        "cache.roundtrip_must_preserve_what_downstream_scoping_reads",
        "storage.lazy_decode_diverges_from_eager",
        "storage.graph_closure_identity_not_renumbered",
    ]
)
_F8 = (
    "platform.version_floor_judged_from_nothing_not_baseline",
    # A package installed with its headers under include/<pkg>/ parses the same
    # as any other layout: an inferred -H directory never shadows libc
    # (protobuf's include/google/protobuf/endian.h vs glibc <endian.h>).
    "extraction.inferred_include_root_shadows_system_header",
    # The clang header backend left layout facts empty that castxml records
    # from the same headers (harness cells: test_clang_backend_layout_matches_castxml,
    # and catalog-wide test_clang_record_layout_matches_castxml_across_the_catalog).
    "extraction.backend_fact_family_parity",
    # A detector matched a type by the spelling one frontend writes (harness
    # cell: test_internal_leaks_match_across_header_backends).
    "evidence.detector_answer_depends_on_frontend_spelling",
    # A newer clang's JSON AST spelling read as absent (clang-latest lane).
    "extraction.clang_ast_shape_version_drift",
    "extraction.aggregate_layout_inverted_by_line",
    "extraction.emulated_compiler_builtin_absent_from_frontend",
    "extraction.linker_summary_flag_read_as_the_fact",
    "scoping.system_header_layout_unrecognized",
    "symbol_rule.single_object_format",
    # A layout detector gated to ELF: a Mach-O pair lost its vtable and thunk
    # findings (harness: test_family_f8_macho_layout.py).
    "macho.layout_detector_blind",
    # A PE/Mach-O header parse discarded when no declaration's spelling met an
    # export (an MSVC DLL against an Itanium parse; a template-only header).
    "extraction.header_surface_discarded_on_export_mismatch",
    # A probe of a slow but working toolchain recorded a different fact than
    # the same toolchain answering fast (harness: test_slow_tools_still_answer).
    "extraction.tool_probe_answer_depends_on_host_load",
    "extraction.layout_derivation_ignores_the_targets_layout_rule",
)
_F7 = (
    "abiforge.import_oracle_loader_diagnostic",
    "tests.producer_fact_expectation_assumed_one_producer",
    "tests.export_expectation_assumed_default_visibility",
    "corpus.pair_that_never_worked_before_the_edit",
    "harness.drives_a_configuration_no_front_end_produces",
    "scanner.position_counter_skips_a_line_kind",
    # Masked by suite-wide shared interpreter state: passed in a full run,
    # failed alone (test isolation), hence F7 rather than OTHER.
    "imports.first_import_order_cycle",
    "imports.side_effect_import_reorders_registration",
    "guard.differential_test_shares_state_with_itself",
    "invariant.blanket_assertion_over_widened_population",
    "test_double.narrower_than_the_real_signature",
    "test_fixture.host_artifact_assumed_capability",
    "test_harness.destructive_reset_of_a_caller_supplied_path",
    "test_harness.git_inherits_developer_signing_config",
    # verify.py held a step's output until the child exited, so a lane that
    # stalled could not show which test it was running.
    "test_harness.step_output_released_only_on_exit",
    # gen_repo_facts counted the suite in one pass under a fixed 120 s cap
    # (107 s on main).
    "test_harness.suite_wide_measurement_under_a_fixed_budget",
    "test_harness.nested_session_prunes_outer_temp_root",
    "test_infra.autouse_allocator_cannot_recover",
    "test_infra.caller_owned_directory_fabricated",
    "tests.constructed_environment_drops_ambient_mitigation",
    "tests.dead_harness_reads_as_a_passing_control",
    # validate_examples.py scored a catalog cell on its verdict alone, so a
    # lane missing every calibration kind still read PASS.
    "tests.verdict_only_gate_hides_missing_calibration_kind",
    "tests.gate_rescores_a_finding_from_its_kind",
    "abiforge.coverage_floor_left_to_the_draw",
    "abiforge.verdict_vocabulary_lags_the_product",
    "abiforge.absent_attribute_read_as_absent_entity",
    "tests.fixture_fabricates_a_state_the_types_forbid",
    "tests.locale_dependent_repo_text_read",
    "tests.host_dependent_expectation",
    "tests.language_rule_oracle_restates_the_detector",
)
_F9 = (
    "serialization.interpreter_dependent_str_subclass_token",
    # Stored bytes followed hash-seed-dependent producer insertion order.
    "serialization.stored_bytes_depend_on_producer_iteration_order",
    "concurrency.per_thread_state_in_inherited_context",
    # Subprocess text followed the host locale (cp1252 on Windows < 3.15).
    "tooling.child_process_text_in_the_host_locale",
)
_F10 = (
    "concurrency.abandoned_child_outlives_failed_owner",
    "lifecycle.counter_or_handle_used_past_its_release",
)
_F11 = (
    "measurement.forked_tree_rss_overstates_memory",
    "measurement.process_wide_peak_read_as_one_write",
)
_F22 = ("abiforge.expectation.source_break_disclosed_at_binary_depth",)
_F24 = ("policy.same_client_failure_scored_by_the_carrier",)
_F23 = ("ci.action_install_outside_worker_environment",)
_F21 = (
    "extraction.declared_language_linkage",
    "matching.symbol_join_drops_the_second_edit",
    "extraction.header_only_name_unobserved",
    "compare.implicit_member_semantics",
    "scoping.dependency_usage_read_as_declaration",
    "extraction.unnamed_record_layout_dropped",
    "scoping.visible_template_treated_as_opaque",
    "classification.removed_virtual_slot_read_as_plain_removal",
    "comparability.runtime_abi_selector_refused_instead_of_reported",
    "classification.demangled_signature_used_as_entity_name",
    "classification.one_sibling_of_a_change_kind_family_read",
    # A const object's changed initializer read as nothing on the binary lane,
    # while the same edit under headers reads as VAR_VALUE_CHANGED.
    "extraction.binary_only_const_initializer_not_read",
    # long -> unsigned long read as equivalent, int -> unsigned as a break.
    "classification.type_property_ignored_beyond_a_size",
    "classification.slot_rule_stops_at_a_derivation",
    # Supplying sources raised an unchanged fact's verdict (2026-12-05).
    "evidence.richer_tier_raises_an_unchanged_fact",
    "classification.lane_missing_a_fact_another_lane_carries",
)
_F12 = (
    # The public-root probe read only `/I` from a CL-mode argv, so a `-I` or
    # `/external:I` include root was never probed while the replay read a
    # different operand set from the same driver spelling.
    "extraction.msvc_include_operand_spelling_not_probed",
)
_F13 = (
    "extraction.compile_entry_collapsed_to_first_source",
    "evidence.build_fact_attributed_to_the_wrong_target",
    "policy.build_option_scored_over_the_result_it_controls",
)
_F14 = (
    "extraction.vector_type_collapsed_to_plain_array",
    "extraction.dwarf_array_bound_erased",
    "extraction.dwarf_out_of_line_definition_dropped",
    "extraction.dwarf_lane_drops_a_recorded_fact",
    "extraction.portable_fact_read_on_one_architecture",
    "extraction.declared_entity_dropped_with_its_definition",
    "extraction.known_build_option_not_told_to_debug_reader",
    "compare.bare_alias_pairs_two_typedefs",
    "extraction.fact_of_one_source_dropped_beside_another",
    "extraction.one_of_two_spellings_read",
    "extraction.compatibility_shim_adds_declarations",
    "extraction.compiler_identity_includes_its_install_path",
    "extraction.slot_spelling_differs_from_its_record",
    "compare.declaration_order_read_as_vtable_order",
    "extraction.variable_alignment_misread_as_declared",
)
_F15 = (
    "extraction.castxml_vector_element_not_modelled",
    "extraction.castxml_function_type_collapsed_to_opaque_tag",
    "extraction.castxml_explicit_specialization_unrecorded",
)
_F16 = (
    "report.shared_display_budget_starvation",
    "report.markdown_size_unbounded_by_finding_count",
)
_F17 = ("extraction.header_dialect_not_recovered_from_binary",)

#: id -> reason it belongs to no shared family.
OTHER_REASONS: dict[str, str] = {
    "classification.unresolvable_symbol_version_scored_as_risk": (
        "symbol-version binding classification; a single owner "
        "(diff_versioning.detect_version_node_changes) with its own exhaustive "
        "loader-rule oracle, no sibling class shares a harness"
    ),
    "templates.explicit_instance_removal_read_as_visibility_change": (
        "removal-vs-export classification of a template instance; no sibling "
        "shares a harness yet (the removal rule is a single-owner decision in "
        "compare/template_instance_absence.py)"
    ),
    "guard.platform_convention_without_a_gate": "platform convention lint gate",
    "ci.inert_concurrency_group_key": "GitHub workflow configuration",
    "ci.instrumentation_without_a_consumer": "GitHub workflow configuration",
    "ci.path_filter_omits_own_build_infrastructure": "GitHub workflow configuration",
    "ci.shared_budget_over_heterogeneous_matrix": "GitHub workflow configuration",
    "ci.unrelated_apt_source_gates_the_job": "GitHub workflow configuration",
    "shell.empty_array_expansion_under_nounset": "shell-script semantics",
    "tooling.platform_dependent_record_separator": "developer tooling text I/O",
    "config.env_flag_value_domain": "environment-variable parsing",
    "config.input_granted_unrelated_authority": "trust-boundary authority",
    "config.textual_substitution_into_a_structured_document": "document templating",
    "cli_surface.derived_table_lost_in_its_own_encoding": "Action option-table encoding",
    "cli_surface.destination_collision_checked_only_by_exact_path": "output-path handling",
    "cli_surface.retired_spelling_in_remediation": "user-facing message text",
    "report.untrusted_value_escapes_its_cell": "report rendering escaping",
    "storage.out_of_band_snapshot_reader_envelope_drift": "storage envelope readers",
    "storage.safety_limit_used_as_allocation_size": "storage resource limits",
    "storage.third_party_contract_at_scale": "third-party codec contracts",
    "serialization.str_enum_downcast_via_generic_rewrite": "serialization codec",
    "policy.disposition_conservation": "policy disposition audit (ADR-067)",
    "compare.order_independent_reorder_refused": "comparability gate header-order proof (ADR-082)",
    "package.ar_magic_is_not_deb": "package format sniffing (ar archives)",
    "templates.fn_type_arguments_counted_as_template_arguments": "template argument counting",
}

FAMILY_OF: dict[str, str] = {}
for _key, _ids in (
    ("F1", _F1),
    ("F2", _F2),
    ("F3", _F3),
    ("F4", _F4),
    ("F5", _F5),
    # Found by the compatible-rebuild corpus sweep (F6's own harness lists
    # its integration matrix); an inferred observation gated as the fact.
    (
        "F6",
        (
            "evidence.bound_read_as_measured_value",
            "ownership.std_customization_point_over_runtime_types_read_as_users",
        ),
    ),
    ("F7", _F7),
    ("F8", _F8),
    ("F9", _F9),
    ("F10", _F10),
    ("F11", _F11),
    ("F21", _F21),
    ("F22", _F22),
    ("F23", _F23),
    ("F24", _F24),
    ("F12", _F12),
    ("F13", _F13),
    ("F14", _F14),
    ("F15", _F15),
    ("F16", _F16),
    ("F17", _F17),
    (
        "F18",
        (
            "storage.republish_overwrites_live_ref",
            "storage.package_gc_or_lock_breaks_a_live_package",
        ),
    ),
    (
        "F19",
        (
            "trust_boundary.shell_workflow_injection",
            "action.supplied_code_runs_before_the_gate",
            # A stale report at a destination read as this run's result.
            "tooling.host_tool_output_trusted_by_its_shape",
            # Another commit's same-named build judged as an untrusted
            # producer of the base instead of as no build of the base.
            "action.other_commit_artifact_read_as_untrusted_base",
            "action.merge_queue_base_build_ignored",
            # The event's older base demanded in place of the merged one.
            "action.event_base_read_as_the_merged_base",
            # A temporary merge commit taken for the base of a stacked PR.
            "action.stacked_pr_base_is_a_temporary_merge_commit",
        ),
    ),
    (
        "F20",
        (
            "observability.declared_value_misses_observed_emission",
            # A declared observability (a carrier, an unlicensed ceiling) must
            # cover the configuration the edit is observed in.
            "abiforge.expectation.observed_only_where_recorded",
            "abiforge.expectation.secondary_effect_of_an_edit",
        ),
    ),
    ("OTHER", tuple(OTHER_REASONS)),
):
    for _id in _ids:
        if _id in FAMILY_OF:
            raise ValueError(f"bug class {_id!r} assigned to two families")
        FAMILY_OF[_id] = _key


def family_counts() -> dict[str, int]:
    """Number of registered bug classes per family key."""
    counts = dict.fromkeys(FAMILIES, 0)
    for key in FAMILY_OF.values():
        counts[key] += 1
    return counts
