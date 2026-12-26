# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""Harness H5: every inventoried optimization site and the cell that bypasses it."""

from __future__ import annotations

# ── coverage table: every inventoried site -> the cell that bypasses it ─────
# A cell name is *checked*: its reference run called the site's bypass. ``UNCOVERED: ...`` says why no cell does.

R, B, H = "release.memo", "binary.memo", "headers.memo"
D = "same_content.memo"  # Stored copies that require snapshot_content_digest.
L = "capture_source.memo"  # tests/test_checkout_stable_hashing.py
F = "field_transitions.memo"  # tests/test_struct_field_type_cross_tier_fold.py
_NEEDS_L5 = "UNCOVERED: L3-L5 build-source graph extraction (needs a compile database + clang); no in-process fixture reaches it"
COVERAGE: dict[str, str] = {
    **{
        f"abicheck.compare.{site}": f"UNCOVERED: read from the snapshot its object holds for one comparison. Pinned by tests/{test}"
        for test, sites in {
            "test_declaration_removed_export_kept.py": [
                "declaration_removed_export_kept::memoized_property::_LinkerNames._resolved"
            ],
            "test_member_type_proof.py": [
                "member_types::memoized_property::_Side._by_leaf"
            ],
            "test_member_moves.py": [
                "layout_build_config::memoized_property::_KeptBytes._indexes"
            ],
            "test_public_header_files.py": [
                "header_files::memoized_property::_Tree.files"
            ],
            "test_one_spelling_two_types.py": [
                "alias_meaning::memoized_property::AliasMeanings._names_moved"
            ],
            "test_operator_operands.py": [
                f"operator_operands::memoized_property::_Side.{n}"
                for n in (
                    "_constructors",
                    "_conversions",
                    "_member_templates",
                    "enums",
                    "records",
                )
            ],
        }.items()
        for site in sites
    },
    "abicheck.compare.naming_conventions::memoized::demangled_signature": "UNCOVERED: a pure function of one mangled name (demangle then split); H5 has no symbols-only SYCL overload cell. Pinned by tests/test_sycl_overload_mangled_evidence.py",
    "abicheck.compare.naming_conventions::memoized::_mangled_first_param_is_sycl_queue": "UNCOVERED: a pure predicate over one mangled name; H5 has no SYCL queue-parameter cell. Pinned by tests/test_sycl_overload_mangled_evidence.py",
    "abicheck.buildsource.source_selection::memoized::_pattern_regex": "UNCOVERED: a pure compile of one glob pattern; no H5 cell excludes sources. Pinned by tests/test_source_selection.py (patterns against hand-listed matches)",
    "abicheck.model.knowledge.rules::memoized::load_pack": "UNCOVERED: reads the packaged pack.json once per process; the file is immutable package data. Pinned by tests/test_knowledge_pack_layout.py (LAYOUT_SWITCHES equals the pre-migration set) and tests/test_knowledge_pack.py (committed pack validates)",
    "abicheck.model.knowledge.rules::memoized::parse_config": "UNCOVERED: a pure parse of one '{B,H}' string into an atom set. Pinned by tests/test_knowledge_pack.py (exhaustive 1-3 atom configurations against set arithmetic)",
    "abicheck.model.knowledge.rules::memoized::parse_version": "UNCOVERED: a pure parse of one dotted version string. Pinned by tests/test_knowledge_pack.py (range check vs toolchain_scope over a version grid, malformed-version refusals)",
    "abicheck.compare.field_pointee_qualifier::memoized::field_pointee_qualifier_changed": "UNCOVERED: a pure predicate over two field type spellings, repeated across fields sharing a spelling; no H5 cell changes a field pointee qualifier. Pinned by tests/test_field_pointee_qualifier.py (all 72 ordered pairs over 9 spellings against a hand-written shape/qualifier table)",
    "abicheck.compare.instantiation_replacement::memoized::_parsed": "UNCOVERED: one mangled name's entity-name parse shared by the signature and name-key reads; no cell pairs a changed instantiation. Pinned by tests/test_instantiation_replacement.py (hand-written Itanium oracle)",
    "abicheck.compare.instantiation_replacement::memoized::_name_key": "UNCOVERED: a pure parse of one mangled name's name encoding, counted once per symbol by pairing and by diff_templates; no cell pairs a changed instantiation. Pinned by tests/test_instantiation_replacement.py (hand-written Itanium oracle)",
    "abicheck.compare.instantiation_replacement::memoized::instantiation_signature": "UNCOVERED: a pure parse of one mangled name, the same symbol read by pairing and by diff_templates; no cell pairs a changed instantiation. Pinned by tests/test_instantiation_replacement.py (hand-written Itanium oracle)",
    "abicheck.compare.overload_set_key::memoized::overload_set_key": "UNCOVERED: a pure spelling key of one qualified name; no cell reroutes an overload set. Pinned by tests/test_overload_set_key.py (hand-written scope table and spelling permutations)",
    "abicheck.compare.constructor_replacement::memoized::_class_constructed_by": "UNCOVERED: a pure parse of one linker name; no cell replaces a constructor. Pinned by tests/test_constructor_pairing.py (compiled constructors of plain, nested and template classes)",
    "abicheck.storage.json_strings::memoized::parse_document.shared": "UNCOVERED: H5 CLI cells use balanced; low-memory string pooling has generated stdlib-JSON equivalence, mutable-ownership and reference-bypass guards in tests/test_performance_boundaries.py",
    # ---- memoized functions ----
    "abicheck.storage.code_identity::memoized::abicheck_code_fingerprint": B,
    "abicheck.storage.wire_record_extensions::memoized::_known_fields": "UNCOVERED: a pure per-class field-name set read from the dataclass definition, which never changes within one process; no cell varies a model class. Its output is pinned by tests/unit/storage/test_package_carriers_roundtrip.py (generated nested unknown keys round-trip exactly)",
    "abicheck.storage.wire_record_extensions::memoized::nested_record_classes": "UNCOVERED: a pure per-class map from field name to nested record class, read from the model type hints, fixed within one process; no cell varies a model class. Pinned by tests/unit/storage/test_package_carriers_roundtrip.py (unknown keys preserved at every nesting depth)",
    "abicheck.buildsource.export_declaration_evidence::memoized::_leaf_declaration_re": "UNCOVERED: pure compile of a regex from a symbol leaf; no cell runs cross-source export accounting with headers. Its equivalence is pinned by tests/test_textual_declaration_hint_compile_bound.py (character-scan oracle)",
    "abicheck.extract.builtin_abi::memoized::_plain_char_probe": "UNCOVERED: DPC++ C-probe rejection itself is checked by test_dump_cache_single_tier.py against fresh extraction across host and device contexts, but the general CLI matrix does not run icpx",
    "abicheck.extract.builtin_abi::memoized::plain_char_is_unsigned": "UNCOVERED: a compiler predefined-macro probe memoized on (compiler binary, option tokens); no cell varies the compiler within one process. Its answer is pinned by the castxml fundamental-fact tests and by tests/test_abi_retype_lanes.py across the three lanes",
    "abicheck.extract.builtin_abi::memoized::probe_builtin_abi": "UNCOVERED: a compiler layout probe memoized on (compiler binary, option tokens); no cell varies the compiler within one process. Its answers are pinned by tests/test_abi_retype_lanes.py across the three header lanes and by tests/test_abi_fundamental.py",
    "abicheck.extract.headers.castxml.abi_fundamental::memoized::_builtin_encoding": "UNCOVERED: a pure builtin-spelling to encoding lookup; no cell varies a spelling outside the closed builtin table. Pinned by tests/test_abi_fundamental.py",
    "abicheck.extract.headers.castxml.clang_semantics_join::memoized::_file_mentions_exception_spec": "UNCOVERED: a per-file text scan memoized on (mtime, size); no cell edits a header between two dumps in one process. The gate it feeds is pinned by tests/test_castxml_clang_semantics_join.py::test_mention_gate_reads_only_local_headers",
    "abicheck.extract.headers.castxml.function_type_cc::memoized::_file_mentions_calling_convention": "UNCOVERED: a per-file text scan memoized on (mtime, size); no cell edits a header between two dumps in one process. The gate it feeds is pinned by tests/test_function_type_calling_convention.py::test_clang_pass_gate_reads_every_castxml_file",
    "abicheck.extract.headers.castxml.calling_convention::instance_memo::_WINDOW_MEMO": "UNCOVERED: a per-parse memo of a declaration's blanked source window, pinned to the cached lines list; no cell parses one header twice in one context with different text. Pinned by tests/test_castxml_code_window_memo.py",
    "abicheck.compare.internal_leak_names::memoized::_leaf_index": "UNCOVERED: a pure leaf -> qualified-name index of one frozenset of record identities (no heuristic, no I/O); no cell asks whether a bare type-change symbol is internal. The answers it feeds are pinned by tests/test_detector_frontend_spelling.py in three spellings",
    "abicheck.diff_types_vtable::memory_cache::_SIGNATURE_INDEX": "UNCOVERED: a pure per-map index of virtual member functions by signature, keyed by the map object's identity (held, so the id is never reused); no cell mutates a function map between two vtable diffs. Its answers are pinned by tests/test_covariant_return_and_override_slots.py (override slot reuse in both directions)",
    "abicheck.compare.abi_equivalent_retype::memoized::_split_indirect": "UNCOVERED: a pure tokenization of one C++ pointer/reference spelling (no I/O, no process state); no cell varies a spelling's meaning within one process. Its answers are pinned by tests/test_abi_equivalent_retype.py (table of downgraded and still-breaking shapes)",
    "abicheck.compare.typedef_respelling::memoized::_one_type": "UNCOVERED: a pure comparison of two type spellings with the type a mangled name encodes; no cell varies it within one process. Pinned by tests/test_method_edit_siblings.py (alias and default-argument rows)",
    "abicheck.compare.typedef_respelling::memoized::template_like": "UNCOVERED: a pure test of one type spelling (no I/O, no process state); no cell varies a spelling within one process. Its answers are pinned by tests/test_encoded_type_match.py (template, user type and builtin spellings)",
    "abicheck.policy.type_named_finding::memoized::_type_level_kind": "UNCOVERED: a pure lookup of a ChangeKind's catalog entity, fixed for the process; no cell varies the catalog. Pinned by the type/enum-kind sweep in the type-named-finding tests",
    "abicheck.compare.type_name_boundary::memoized::occurs_as_identifier": "UNCOVERED: a pure whole-identifier test of one name in one type spelling (no I/O, no process state); no cell varies a spelling within one process. Its answers are pinned by tests/test_affected_symbols_identifier_boundary.py against a lookaround regular expression over generated spellings",
    "abicheck.compare.covariant_return::memoized::_split": "UNCOVERED: a pure split of one return-type spelling into class name and indirection; no cell varies it within one process. Pinned by tests/test_covariant_return_and_override_slots.py (offset-rule table)",
    "abicheck.compare.enum_underlying::memoized::underlying_byte_size": "UNCOVERED: pure table lookup of an integer spelling (and the side's long width); no cell compares header enums whose underlying types differ. Its values are pinned against ctypes by tests/unit/compare/test_enum_underlying_size.py",
    "abicheck.policy.selectors::memoized::_ns_forms": "UNCOVERED: pure function of a symbol name (demangle + template-argument strip); no cell runs a namespace suppression rule. Its equivalence is pinned by tests/test_disposition_hot_path_equivalence.py",
    "abicheck.model.semantic_ir_function_signature::memoized::_shared_present": B,
    "abicheck.storage.code_identity::memoized::abicheck_modules_fingerprint": H,
    "abicheck.model.int_spelling::memoized::canonical_int_runs": "UNCOVERED: pure string-to-string canonicalization of integer specifier runs; no reference-mode bypass cell applies. Its output is pinned by tests/test_frontend_kind_parity_normalization.py (same-type groups equal, distinct types unequal, against hand-written tables)",
    "abicheck.model.graph_identity::memoized::closure_discriminator_free_identity": "UNCOVERED: pure string memo over closure spellings; no reference-mode bypass cell applies. Its behaviour is pinned by tests/test_closure_respelling.py property tests instead",
    "abicheck.buildsource.header_compile_context::memoized::_include_pattern": _NEEDS_L5,
    "abicheck.buildsource.source_extractors.castxml::memoized::_castxml_tool_version": "UNCOVERED: L4 castxml source extractor tool probe; build-source path only",
    "abicheck.buildsource.source_extractors.clang::memoized::_clang_compiler_family": "UNCOVERED: L4 clang source extractor tool probe; build-source path only",
    "abicheck.buildsource.source_extractors.clang::memoized::_clang_compiler_version": "UNCOVERED: L4 clang source extractor tool probe; build-source path only",
    "abicheck.buildsource.toolchain_probe::memoized::_clang_accepts_target": "UNCOVERED: clang cross-target probe; needs clang and a --target build",
    "abicheck.buildsource.type_graph_names::memoized::_base_type_name": _NEEDS_L5,
    "abicheck.compare.cxx_type_identity::memoized::scope_of": "UNCOVERED: a pure read of one mangled name's scope; no cell varies it within one process. Pinned by tests/test_cxx_type_respelling.py (scope table)",
    "abicheck.compare.callable_keys::memoized::_callable_key": H,
    "abicheck.compare.template_pattern_arity::memoized::count_top_level_template_args": "UNCOVERED: a pure count over one name string (no snapshot or environment input); the cells' fixtures carry no template instantiation. Its answers are pinned by tests/test_diff_templates_fn_type_arity.py",
    "abicheck.compare.parameter_facts::memoized::_pointee_qualifier_delta": H,
    "abicheck.workflows.evaluation_identities::memoized::builtin_policy_identity": R,
    "abicheck.workflows.evaluation_identities::memoized::severity_preset_identity": "UNCOVERED: reached only under --severity-preset; pure function of a packaged preset name",
    "abicheck.demangle::memoized::demangle": R,
    "abicheck.diff_helpers::memoized::depth_aware_bare_name": B,
    "abicheck.diff_symbols_renames::memoized::_rename_name_parse": "UNCOVERED: rename heuristics need a removed+added pair with matching fingerprints; no cell fixture has one",
    "abicheck.extract.headers.clang.abi_target::memoized::_default_triple": "UNCOVERED: clang's default -print-target-triple, memoized on (executable, content digest); no cell varies the clang binary within one process. The rule it feeds is pinned by tests/test_clang_binary_abi_target.py, which re-probes a Windows-default clang through the real CLI",
    "abicheck.extract.headers.toolchain::memoized::_executable_sha256": H,
    "abicheck.extract.headers.toolchain::memoized::_probe_default_language_standard": H,
    "abicheck.extract.headers.castxml.probe::memoized::_castxml_help": H,
    "abicheck.extract.headers.castxml.probe::memoized::castxml_supports_native_template_evidence": "UNCOVERED: the H5 header cell uses C; tests/test_castxml_native_template_evidence.py checks the C++ probe with reference mode and binary replacement",
    "abicheck.extract.headers.toolchain::memoized::_tool_target_triple": H,
    "abicheck.extract.headers.toolchain::memoized::_tool_version_output": H,
    "abicheck.elf_symbol_filter::memoized::is_abi_relevant_elf_symbol": B,
    "abicheck.extract.target_platform_probe::memoized::_probe_target_platform": H,
    "abicheck.extract.target_platform_probe::memoized::_probe_target_macros": H,
    "abicheck.model.c_array_declarators::memoized::_flexible_array_match": "UNCOVERED: pure declared-bound parse checked against compiled GNU zero-bound and flexible-array witnesses in test_abiforge_c_abi_l2.py",
    "abicheck.model.c_array_declarators::memoized::is_flexible_array_member": "UNCOVERED: pure field classification checked by the complete-reference schedules in test_compiler_flexible_arrays.py",
    "abicheck.model.type_indirection::memoized::pointer_to_fixed_array": "UNCOVERED: pure declarator spelling normalization checked by live/stored fixed-array return witnesses in test_abiforge_c_abi_l2.py",
    "abicheck.model.type_indirection::memoized::pointer_to_function_or_fixed_array": "UNCOVERED: pure result declarator normalization checked by C23 array and callback return witnesses in test_abiforge_c_abi_l2.py",
    "abicheck.extract.target_platform_probe::memoized::_probe_sycl_device_platform": "UNCOVERED: H5 does not replay a selected SYCL device job",
    "abicheck.extract.path_aliases::memoized::_canonical_spelling": H,
    "abicheck.extract.path_aliases::memoized::_source_header_alias_segments": H,
    "abicheck.model.signature_normalization::memoized::_canonicalize_top_level_param_type": R,
    "abicheck.model.type_identifiers::memoized::_type_identifiers_cached": R,
    "abicheck.compare.template_surface::memoized::mask_operator_symbols": B,
    "abicheck.compare.template_surface::memoized::strip_template_args": B,
    "abicheck.extract.dpcpp_jobs::memoized::_host_only_single_pass": "UNCOVERED: DPC++ driver pass probe; needs an icx/icpx compiler",
    "abicheck.extract.dpcpp_jobs::memoized::host_and_device_are_available": "UNCOVERED: H5 uses non-SYCL compiler invocations; this probe requires a SYCL driver plan",
    "abicheck.compare.qualified_name_normalization::memoized::_segments_cached": B,
    "abicheck.diff_namespaces::memoized::_scope_path_of": "UNCOVERED: reached only for a removed experimental-namespace declaration with a signature; no cell fixture has one",
    "abicheck.policy.classification::memoized::policy_kind_sets": R,
    "abicheck.compare.template_surface::memoized::template_angle_depth": H,
    "abicheck.diff_templates::memoized::function_overload_stem": B,
    "abicheck.diff_templates::memoized::_strip_param_signature": B,
    "abicheck.name_classification::memoized::canonicalize_type_name": R,
    "abicheck.name_classification::memoized::strip_anonymous_type_location": H,
    "abicheck.schemas.documents::memoized::load_aggregate_report_schema": "UNCOVERED: schema loader for `aggregate` only; returns packaged JSON",
    "abicheck.schemas.documents::memoized::load_audit_report_schema": "UNCOVERED: schema loader for audit reports only; returns packaged JSON",
    "abicheck.schemas.documents::memoized::load_audit_set_report_schema": "UNCOVERED: schema loader for directory audit-set reports only; returns packaged JSON",
    "abicheck.schemas.documents::memoized::load_bundle_facts_schema": "UNCOVERED: schema loader for the stored BundleFacts JSON document; returns packaged JSON",
    "abicheck.schemas.documents::memoized::load_bundle_facts_archive_manifest_schema": "UNCOVERED: schema loader for the BundleFacts archive manifest; returns packaged JSON",
    "abicheck.schemas.documents::memoized::load_compare_report_schema": "UNCOVERED: schema loader used by validation tooling, not by compare itself",
    "abicheck.schemas.documents::memoized::load_compare_summary_schema": "UNCOVERED: packaged summary schema for validation tooling only, exercised by tests/test_cli_compare_summary.py",
    "abicheck.storage.closure_identity::memoized::_anon_type_ordinal_matches_cached": "UNCOVERED: stored-closure identity for anonymous types; needs a ProjectSnapshot fixture",
    # ---- memoized properties ----
    "abicheck.compare.qualified_field_transitions::memoized_property::_Side.headers": F,
    "abicheck.compare.qualified_field_transitions::memoized_property::_Side.resolver": F,
    "abicheck.buildsource.source_extractors.clang_lambda_scope::memoized_property::CaptureSource.data": L,
    "abicheck.extract.headers.clang.explicit_specialization_records::memoized_property::SpecializationContext._scalar_member_aliases": "UNCOVERED: H5 has no dependent partial specialization that forwards a scalar member alias",
    "abicheck.compare.edge_query::memoized_property::EdgeEvidence._ambiguous_spellings": "UNCOVERED: edge queries over a header-graph projection; needs L5 source graph",
    "abicheck.compare.edge_query::memoized_property::EdgeEvidence._entity_nodes": "UNCOVERED: edge queries over a header-graph projection; needs L5 source graph",
    "abicheck.compare.edge_query::memoized_property::EdgeEvidence._ownership": "UNCOVERED: edge queries over a header-graph projection; needs L5 source graph",
    "abicheck.compare.edge_query::memoized_property::EdgeEvidence._projection": "UNCOVERED: edge queries over a header-graph projection; needs L5 source graph",
    "abicheck.compare.edge_query::memoized_property::EdgeEvidence._refs": "UNCOVERED: edge queries over a header-graph projection; needs L5 source graph",
    "abicheck.compare.edge_query::memoized_property::EdgeEvidence.debug_types": R,
    "abicheck.compare.edge_query::memoized_property::EdgeEvidence.export_records": R,
    "abicheck.compare.edge_query::memoized_property::EdgeEvidence.exports": R,
    "abicheck.model.elf_facts::memoized_property::ElfMetadata.symbol_map": "UNCOVERED: no in-tree reader remains (the alias fix moved every reader to symbol_aliases); kept for external callers and guarded by test_no_new_code_reader_of_the_collapsed_symbol_map",
    "abicheck.model.elf_facts::memoized_property::ElfMetadata.symbol_aliases": B,
    "abicheck.model.macho_facts::memoized_property::MachoMetadata.export_map": "UNCOVERED: Mach-O only; no Mach-O toolchain on the Linux lanes",
    "abicheck.model.pe_facts::memoized_property::PeMetadata.export_map": "UNCOVERED: PE only; no PE toolchain on the Linux lanes",
    # ---- explicitly keyed memory caches ----
    "abicheck.buildsource.header_include_memo::memory_cache::_MEMO": _NEEDS_L5,
    "abicheck.buildsource.pattern_facts::memory_cache::_SCAN_MEMO": H,
    "abicheck.storage.decode_memo::memory_cache::_FACT_MEMO": D,
    "abicheck.demangle::memory_cache::_BATCH_CACHE_FAIL": R,
    "abicheck.demangle::memory_cache::_BATCH_CACHE_OK": R,
    "abicheck.dumper_ast_config_cpp20::memory_cache::_SCAN_MEMO": "UNCOVERED: C++20 module/dialect header scan; only for headers using C++20 features",
    "abicheck.dumper_ast_config_cpp20::memory_cache::_SHADOW_MEMO": "UNCOVERED: as dumper_ast_config_cpp20._SCAN_MEMO",
    "abicheck.dumper_ast_config_cpp20::header_scan::_find_cpp20_requirements": H,
    "abicheck.extract.header_scan_memo::memory_cache::memoize_header_scan.decorate->MemoryCache": "UNCOVERED: the factory itself; each decorated use is its own header_scan site",
    "abicheck.extract.quoted_include_expansion::memory_cache::_QUOTED_INCLUDES_MEMO": "UNCOVERED: memo of quoted-#include expansion for header-only surface reconciliation; no reference cell reaches it. Its equivalence (memoized expansion == fresh brute-force expansion) is pinned by tests/test_quoted_include_expansion_memo.py",
    "abicheck.elf_metadata::memory_cache::_PARSE_MEMO": B,
    "abicheck.policy.reclassify::memory_cache::_KIND_BUCKETS": "UNCOVERED: reached only when a policy carries two or more reclassify rules",
    "abicheck.policy.type_spelling::memory_cache::_strip_ptr_memo": R,
    # ---- request-scoped and instance memos ----
    "abicheck.buildsource.type_graph_index::scoped_cache::_AST_DERIVED": H,
    "abicheck.comparability_fields::scoped_cache::_PATH_MEMO": H,
    "abicheck.buildsource.header_graph_ast_projection::scoped_cache::_BISECTION_SCOPE": _NEEDS_L5,
    "abicheck.buildsource.export_account_decision::scoped_cache::_CONTEXTS": H,
    "abicheck.policy.admitted_templates::scoped_cache::_TEMPLATES": H,
    "abicheck.compare.detection_memo::scoped_cache::_MEMO": R,
    "abicheck.model.comparison_memo::scoped_cache::_MEMO": R,
    "abicheck.surface_graph::scoped_cache::_GRAPHS": "UNCOVERED: shared only under --pattern-verdicts plus --surface-metrics; tests/test_surface_graph_sharing.py states its contract",
    "abicheck.storage.snapshot_digest_cache::scoped_cache::_SCOPE": D,
    "abicheck.extract.cache_input_digest::scoped_cache::_TREE_MEMO": H,
    "abicheck.extract.quoted_include_expansion::scoped_cache::_RESOLVED": H,
    "abicheck.extract.unparseable_header_memo::scoped_cache::_SCOPE": "UNCOVERED: request-scoped unparseable-header search shared by sibling parses; reference parity (the excluded set equals a fresh search) is held by tests/test_unparseable_header_memo.py with a mocked frontend",
    "abicheck.model.graph_identity::shared_scoped_cache::_NORMALIZE_MEMO": "UNCOVERED: opened only while loading a stored L5 source graph; no cell carries one",
    "abicheck.compare.surface_reconcile::instance_memo::PAIR_MEMO": R,
    "abicheck.elf_symbol_filter::instance_memo::_EXPORTED_NAMES_MEMO": B,
    "abicheck.model.export_index::instance_memo::_ELF_INDEX_MEMO": B,
    "abicheck.extract.dwarf_subtree_index::instance_memo::_INDEX_MEMO": B,
    # ---- registered engines (own storage, central switch) ----
    "abicheck.compare.spelling_match_cache::registered::_MATCH_STATS": "UNCOVERED: spelling-pattern matching runs only with an L5 type-reachability graph (#1336's cache); its thread-safety is owned by test_spelling_match_cache_concurrency.py",
    "abicheck.compare.spelling_match_cache::registered::_VOCABULARY_STATS": "UNCOVERED: as _MATCH_STATS",
    "abicheck.storage.header_ast_cache::registered::_AST_SLOT_STATS": "UNCOVERED: the per-thread AST handoff is written only by the clang header backend (--ast-frontend clang); the header cell uses castxml",
    "abicheck.storage.header_ast_cache::registered::_AST_ACQUISITION_STATS": "UNCOVERED: the request-wide AST table is opened by the release fan-out over binaries with headers; no cell builds one",
    # ---- disk caches ----
    "abicheck.workflows.dump.cache.store::disk_cache::SNAPSHOT_DISK_CACHE": B,
    "abicheck.storage.ast_cache_location::disk_cache::AST_DISK_CACHE": H,
    "abicheck.buildsource.header_include_disk_cache::disk_cache::INCLUDE_DISK_CACHE": H,
    "abicheck.buildsource.build_cache::disk_cache::BUILD_EVIDENCE_DISK_CACHE": _NEEDS_L5,
    "abicheck.buildsource.build_cache::disk_cache::SOURCE_ABI_DISK_CACHE": _NEEDS_L5,
    # ---- pools (reference = ABICHECK_REFERENCE_MODE=1: every pool runs inline) ----
    "abicheck.process_resources::pool::BudgetedExecutor.__init__->ThreadPoolExecutor": "release.threads",
    "abicheck.workflows.keyed_thread_pool::pool::run_keyed_in_threads->BudgetedExecutor": "release.threads",
    "abicheck.workflows.client_matrix::pool::run_client_matrix->BudgetedExecutor": "UNCOVERED: H5 runs the single-comparison CLI; the separate client matrix test checks serial and parallel exit ordering and reference-mode bypass",
    "abicheck.workflows.compare.resolve::pool::_resolve_compare_request_once->BudgetedExecutor": "binary.sides",
    "abicheck.buildsource.include_graph_workers::pool::_shared_pool->BudgetedExecutor": _NEEDS_L5,
    "abicheck.buildsource.include_graph_workers::pool::_shared_pool->BudgetedExecutor#2": _NEEDS_L5,
    "abicheck.buildsource.pattern_facts::pool::find_pattern_facts->ProcessPoolExecutor": "UNCOVERED: process pool for large L4 pattern scans (threshold-gated); build-source path only",
    "abicheck.buildsource.header_graph_ast_projection::pool::parse_header_groups_bisecting->BudgetedExecutor": "UNCOVERED: concurrent header-graph bisection waves; reference parity (parts and failures equal the serial walk, in order) is held by tests/test_header_graph_partial_parse.py with a mocked parser",
    "abicheck.extract.unparseable_header_fallback::pool::_probe_remaining->BudgetedExecutor": "UNCOVERED: parallel half-probes of an unparseable-header run; reference parity (exclusions == one-header-per-round loop) is held by tests/test_unparseable_header_round_bounds.py with a mocked frontend",
    "abicheck.extract.unparseable_header_fallback::pool::_confirm_in_context->BudgetedExecutor": "UNCOVERED: in-context re-check of probe-blamed headers; reference parity is held by tests/test_unparseable_header_round_bounds.py with a mocked frontend",
    "abicheck.extract.headers.manifest::pool::_run_tu_fragments->BudgetedExecutor": "UNCOVERED: per-TU pool of a --dump-manifest dump; needs a manifest + castxml",
    # The environment-matrix probe pool; since #1425 also every L5 clang graph pass.
    "abicheck.parallel_probe::pool::run_parallel_probes->BudgetedExecutor": "UNCOVERED: environment-matrix probes (--probe-matrix) and the shared L5 clang AST passes; needs a probe matrix or a compile database + clang",
    "abicheck.workflows.dump.header_graph_prefetch::pool::prefetch_header_graph_ast->BudgetedExecutor": _NEEDS_L5,
    "abicheck.model.target_isa::memoized::parse_producer_target_isa": "UNCOVERED: pure parse of a producer string or note tokens; no reference-mode bypass cell applies. Equivalence is pinned by tests/unit/extract/test_target_isa_producer.py hand-written oracles",
    "abicheck.model.target_isa::memoized::parse_note_target_isa": "UNCOVERED: pure parse of a producer string or note tokens; no reference-mode bypass cell applies. Equivalence is pinned by tests/unit/extract/test_target_isa_producer.py hand-written oracles",
    "abicheck.model.target_isa::memoized::target_isa_from_sources": "UNCOVERED: pure parse of a producer string or note tokens; no reference-mode bypass cell applies. Equivalence is pinned by tests/unit/extract/test_target_isa_producer.py hand-written oracles",
    "abicheck.diff_helpers::memoized::_field_type_genuinely_changed": "UNCOVERED: pure function of two type spellings and a fixed keyword flag it ignores; no reference-mode bypass cell applies, since a bypass would only re-run the same string logic. Its verdicts are pinned by tests/test_anonymous_member_spelling.py (hand-written same-member and real-change tables) and by the field-type unit tests",
    "abicheck.diff_helpers::memoized::_same_anonymous_member_type": "UNCOVERED: pure function of two type spellings (anonymous-placeholder match and normalized equality); no reference-mode bypass cell applies. Pinned by tests/test_anonymous_member_spelling.py (hand-written same-member and real-change tables)",
}
