# Copyright 2026 Nikolay Petrov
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

"""``AbiSnapshot`` on-disk schema version, its full per-bump history, and the
derived "since which version is this fact reliable" thresholds.

Split out of :mod:`abicheck.storage.snapshot_codec` (ADR-061 gap E) purely
to keep that module under the ADR-061 new-file production line ceiling --
the version history itself is unchanged, verbatim, from its original home
in ``serialization.py``/``snapshot_codec.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

# Current schema version for snapshot serialization.
# Increment this whenever the snapshot format changes in a backward-incompatible way:
# an envelope or wire change only (ADR-062 D19). A new optional fact is an
# extension fact (`storage/extension_fact_catalog.py`) and bumps nothing; each
# bump past v69 needs a SCHEMA_BUMP_REASONS row (below).
# v1: initial format (pre-schema-versioning; snapshots without schema_version are treated as v1)
# v2: schema_version field added (PR #89)
# v3: pe/macho metadata fields added (multi-format support)
# v4: provenance metadata (git_commit, git_tag, created_at, build_id)
# v5: build_mode capture (compiler/stdlib/std normalization)
# v6: declaration provenance (source_header + origin on functions/variables/types/enums; ADR-015)
# v7: optional evidence_pack reference (ADR-028; lightweight ref to an out-of-band pack)
# v8: pack ref key renamed evidence_pack→build_source_pack + optional inline-embedded
#     build_source payload (single-artifact UX, PR #356). The bump is deliberate:
#     a v7-only reader knows only the old evidence_pack key, so without it a v8
#     snapshot's renamed provenance would be silently dropped — bumping makes such
#     readers reject the format (forward-version error) instead of misreading it.
# v9: CastXML field const/volatile/mutable facts (TypeField.is_const/
#     is_volatile/is_mutable) and full CV-qualifier type spelling became
#     reliably populated (previously silently dead — see CHANGELOG). Unlike
#     earlier bumps, a pre-v9 snapshot is not merely missing a key — it has
#     real but WRONG data (permanently False booleans, qualifier-less type
#     spelling) that reads identically to a genuine "not const"/"not
#     volatile" fact. `snapshot_from_dict` marks such a snapshot's
#     `the stale 'header_cv' fact family (model.snapshot_reliability)` False so the affected detectors
#     in diff_types.py can skip it, instead of misreporting a false
#     FIELD_BECAME_CONST/VOLATILE/MUTABLE or TYPE_FIELD_TYPE_CHANGED purely
#     from a tool upgrade comparing a legacy snapshot to a fresh dump of
#     unchanged headers (Codex review, PR #582).
# v10: `--ast-frontend hybrid` (G28 Phase 3) — `AbiSnapshot.ast_producer` can
#     now be `"hybrid"`, and `AbiSnapshot.fact_provenance` records per-fact
#     producer for a snapshot that mixes castxml- and clang-backed
#     declarations. A pre-v10 reader's own detector code has no concept of
#     per-fact provenance at all (it gates purely on whole-snapshot
#     `from_headers`, which a hybrid snapshot also satisfies) — reading a v10
#     hybrid snapshot with pre-v10 code can misread a legitimate producer
#     coverage gap (e.g. a clang-only function's placeholder default value)
#     as a real removal, exactly the false positive the provenance map exists
#     to prevent. Bumping bumps the version-mismatch `UserWarning` in
#     `snapshot_from_dict` for such a reader, giving a visible "upgrade
#     abicheck" signal instead of silence (Codex review).
# v11: persist the resolved header-AST executable/compiler identity and an
#     explicit CastXML→Clang fallback reason.  This makes producer changes
#     observable in saved baselines instead of only in transient logs.
# v12: `Function.hidden_friend_owner` — the qualified name of the class whose
#     body declares an in-class `friend` (resolved from castxml's
#     `befriending` attribute). Lets surface classification demote a hidden
#     friend whose owner lives in a system/private header instead of always
#     retaining it (previously an unconditional exemption keyed only on
#     ChangeKind — see AGENTS.md P0 "hidden-friend origin-before-exemption").
#     Purely additive: a pre-v12 reader loads `hidden_friend_owner` as None,
#     which only means the origin-based demotion cannot fire for that
#     snapshot — the finding stays retained (conservative fallback), never
#     silently mis-demoted.
# v13: `AbiSnapshot.ast_toolchain_supported` / `ast_toolchain_unsupported_reasons`
#     — the outcome of the CastXML version gate (`castxml_policy.py`) run
#     before headers were parsed. Purely additive: a pre-v13 reader loads both
#     as their defaults (None / []), i.e. "gate outcome unknown" — the same
#     conservative default a fresh in-memory snapshot has before any gate ran.
# v14: ADR-050 D1 — ``AbiSnapshot.contract`` (profile/scope fingerprints
#     proving the extraction contract two snapshots were compared under).
#     Unlike every earlier bump, this one is *verdict-blocking*: a reader
#     that doesn't recognize ``contract`` would silently compare two
#     possibly-incomparable snapshots and produce an ordinary, wrong verdict
#     — exactly the failure mode ADR-050 exists to close. See
#     ``_MIN_SCHEMA_VERSION_REQUIRING_HARD_REJECTION`` below:
#     ``snapshot_from_dict``'s hard-rejection guard protects any reader BUILT
#     FROM THIS COMMIT ONWARD whose own ``SCHEMA_VERSION`` constant is below
#     a future verdict-blocking bump's threshold — it cannot, and structurally
#     never could, retroactively protect an already-released pre-v14 install
#     (e.g. a deployed abicheck whose ``SCHEMA_VERSION`` is 13): such a reader
#     simply does not contain this guard's code at all, so it falls through
#     to the ordinary warn-and-continue path every earlier additive bump got,
#     silently drops the unrecognized ``contract`` key, and produces an
#     ordinary verdict (Codex review, PR #624) — no in-band schema-version
#     change can close that gap for code that already shipped without it.
#     `checker.compare`'s ``contract_coverage="partial"`` disclosure (ADR-050
#     D2) is the mitigation available for exactly this case -- but it comes
#     from whichever *v14-aware* `compare()` later evaluates the resulting
#     pair, never from the pre-v14 reader that did the dropping (that reader
#     predates the coverage logic too, and stays just as unaware of the drop
#     as it was of ``contract`` itself; Codex review, PR #624). A pair where
#     one side's contract is missing -- whether dropped by an old re-save or
#     never populated -- is reported as partially covered rather than
#     silently full, once a current reader does the comparing. As of this
#     PR no real producer populates ``contract`` yet (``dumper.py`` wiring
#     is separate, later work), so there is no snapshot in the wild today
#     for an old reader to mis-handle.
# v15: `AbiSnapshot.ast_resolved_standard` / `ast_cplusplus_macro` /
#     `ast_compile_args` / `ast_sysroot` — structured compile-context
#     provenance for the header-AST parse (P1 toolchain-profile audit):
#     the resolved C/C++ standard actually used (explicit or heuristic-forced
#     "gnu++20"), its standard-mandated `__cplusplus` literal, the ordered
#     extra compiler arguments, and the sysroot. Purely additive (not
#     verdict-blocking like v14's `contract`): a pre-v15 reader loads all
#     four as their defaults (None / None / () / None), i.e. "not recorded"
#     — never mistaken for "the frontend's bare default was explicitly
#     confirmed". Bumped to v15 rather than folded into v14 because v14
#     (ADR-050 D1's `contract`) had already shipped on `main` independently
#     of this work; reusing the same integer for two unrelated additions
#     would make "schema_version 14" ambiguous about which fields a given
#     snapshot actually carries.
# v16: `AbiSnapshot.dwarf_layout_coherence` / `dwarf_layout_coherence_mismatches`
#     (P0 evidence-coherence audit) — observability over
#     `dumper_layout_backfill.backfill_dwarf_layout`'s existing DWARF-vs-
#     header-AST corroboration (unchanged: it already refused to merge an
#     uncorroborated record's layout before this bump, so no snapshot
#     gained different *data*, only a visible record of that refusal).
#     `dwarf_layout_coherence` is one of "matched"/"partial"/"mismatch"/
#     "unavailable", or `None` on any snapshot not built via the clang L2
#     backend (castxml computes layout directly — not a coherence question)
#     — see `AbiSnapshot`'s own field docstring. Purely additive: a pre-v16
#     reader loads both as their conservative "not recorded" defaults
#     (`None` / `()`).
# v17: `AbiSnapshot.frontend_context_kind` (ADR-050 D5, G32 Phase D) — which
#     SYCL/DPC++ AST pass ("host"/"device") a header-AST snapshot was built
#     from, threaded through from `sycl_context.py`'s selector. Purely
#     additive: a pre-v17 reader loads it as its default (`None`), i.e. "not
#     recorded" — the same conservative default a non-SYCL snapshot always
#     had. Bumped (rather than left at v16) so a pre-v17 reader gets the
#     usual version-mismatch `UserWarning` instead of silently discarding
#     this provenance on re-save, matching every other purely-additive bump
#     from v9 onward (Codex review, PR #636).
# v18: `AbiSnapshot.dependency_scope` — records whether `dump`'s default
#     toolchain/system-header exclusion (`dumper_scoping.py`) was applied
#     ("filtered") or opted out of via `--include-system-declarations` ("full").
#     Purely additive: a pre-v18 reader loads it as its default (`None`),
#     i.e. "not recorded". `comparability.check_contracts_comparable`
#     deliberately does NOT treat that `None` as either mode -- an ordinary
#     pre-v18 baseline is usually already-filtered content that simply
#     predates the tag, so assuming "full" would spuriously flag the single
#     most common workflow (compare a cached baseline against a fresh
#     dump). The gate only raises when BOTH sides carry an explicit,
#     differing tag; a `None` on either side is left unchecked on this axis
#     (see `AbiSnapshot.dependency_scope`'s own docstring for the full
#     reasoning).
# v19: the direct-clang (`--ast-frontend clang`) L2 header backend started
#     populating `Function`/`Variable`/`TypeField`/`RecordType`/
#     `EnumType.deprecated` and `EnumType.is_scoped` (G31 Phase C -- see
#     `dumper_clang._clang_deprecated_message`/the enum "scopedEnumTag"
#     handling), both previously castxml-only. Like v9's CV facts, a pre-v19
#     CLANG-producer snapshot has real but WRONG data here -- every one of
#     these fields is unconditionally `None`/`False`, indistinguishable by
#     value alone from a genuine "not deprecated"/"not scoped" fact. Unlike
#     v9 (scoped to castxml), this only affects the `clang`/`hybrid`
#     producer path -- a pre-v19 CASTXML-producer snapshot's own value for
#     these facts was always reliable (G28 Phase 1). `snapshot_from_dict`
#     marks such a snapshot's `the stale 'clang_deprecation' fact family (model.snapshot_reliability)`
#     False so `fact_provenance.fact_producer` can decline to trust it,
#     instead of misreporting a false `*_DEPRECATED_ADDED`/`ENUM_BECAME_SCOPED`
#     purely from a tool upgrade comparing a legacy clang-backed snapshot to
#     a fresh dump of unchanged headers (Codex review, fresh evidence).
# v20: the direct-clang L2 header backend started populating
#     `TypeField.default` (the default member initializer) — G31 Phase C's
#     last remaining fact-completeness gap that backend can actually close,
#     see `dumper_clang_expr._field_initializer_value`. Exactly v19's shape, one
#     version later and for one more fact: a pre-v20 CLANG-producer
#     snapshot's `TypeField.default` is unconditionally `None`, and that
#     field's own docstring makes `None` mean "no initializer" AND "this
#     dumper doesn't capture it" alike — so the stale value is real but
#     WRONG, not merely absent, and cannot be told from a genuine
#     no-initializer field by value. `snapshot_from_dict` marks such a
#     snapshot's `the stale 'clang_field_initializer' fact family (model.snapshot_reliability)` False
#     so `fact_provenance.fact_producer` declines to trust it, instead of
#     reporting a false `FIELD_DEFAULT_INITIALIZER_REMOVED` for every
#     defaulted field purely from a tool upgrade. Tracked as its own flag
#     rather than reusing v19's: a v19 snapshot has reliable
#     deprecated/is_scoped but unreliable field defaults, which one shared
#     flag could not express.
#   21 — G31 Phase C (extract/headers/clang/vtable.py): the direct-clang backend's
#     RecordType.vtable/vptr_offset_bits became real, reconstructed facts
#     instead of an unconditional vtable=[]/vptr_offset_bits=None stub for
#     EVERY record. A pre-v21, clang-producer record's blanket-empty vtable
#     is real-but-WRONG, not merely absent, and cannot be told from a
#     genuine non-polymorphic class by value alone. `snapshot_from_dict`
#     marks such a snapshot's `the stale 'clang_vtable' fact family (model.snapshot_reliability)`
#     False so `diff_types`/`diff_layout` decline to trust it, instead of
#     reporting a false `VPTR_INTRODUCED`/`TYPE_VTABLE_CHANGED` for every
#     already-polymorphic class purely from a tool upgrade (Codex review,
#     fresh evidence, real end-to-end repro against a persisted schema-v20
#     clang snapshot).
#   22 — G31 Phase C (`dumper_clang._clang_param_is_restrict`): the
#     direct-clang backend's `Param.is_restrict` became a real extracted fact
#     instead of the model default `False` for EVERY parameter. castxml had
#     been the only producer of it since it shipped, so this also closes a
#     live cross-backend false positive (`_diff_param_restrict` compares the
#     two bools with no producer gate). Same real-but-WRONG shape as v19-v21:
#     `is_restrict` is a plain bool with no "not collected" state, so a
#     pre-v22 clang/hybrid-producer parameter's blanket False cannot be told
#     from a genuinely unqualified parameter by value alone.
#     `snapshot_from_dict` marks such a snapshot's
#     `the stale 'clang_restrict' fact family (model.snapshot_reliability)` False so
#     `diff_symbols._diff_param_restrict` declines to trust it, instead of
#     reporting a false `PARAM_RESTRICT_CHANGED` for every restrict-qualified
#     parameter purely from a tool upgrade.
#   23 — G31 Phase C continued (`dumper_clang_qualifiers._clang_param_is_va_list`):
#     the direct-clang backend's `Param.is_va_list` became a real extracted
#     fact (x86-64 System V spelling only) instead of the model default
#     `False` for EVERY parameter. No backend had ever populated this fact
#     before (unlike `is_restrict`, castxml never did either — see
#     `diff_param_qualifiers.param_va_list_changes`'s pre-v23 docstring),
#     so this is purely a producer *gaining* the fact, not a cross-backend
#     disagreement, but the schema-version risk is identical: a pre-v23
#     clang-producer parameter's blanket False cannot be told from a
#     genuine non-`va_list` parameter by value alone. `snapshot_from_dict`
#     marks such a snapshot's `the stale 'clang_va_list' fact family (model.snapshot_reliability)`
#     False so `diff_symbols._diff_param_va_list` declines to trust it,
#     instead of reporting a false `PARAM_BECAME_VA_LIST` for every
#     `va_list` parameter purely from a tool upgrade.
#   24 — G31 Phase C continued (`dumper_castxml._CastxmlParser._access_level`
#     applied to `Variable`, and `el.get("init")` applied to `Variable.value`):
#     the castxml backend's `Variable.access`/`Variable.value` became real
#     extracted facts instead of the model defaults (`AccessLevel.PUBLIC`,
#     `None`) for EVERY variable. `Variable.value` needs no reliability flag
#     — `diff_types_abicc_parity._diff_var_values` already declines per-pair
#     unless BOTH sides are non-`None`, so a legacy blanket-`None` side is
#     silently skipped, never misread. `Variable.access` has no such
#     "unknown" state (a plain enum, PUBLIC by construction), so the same
#     real-but-WRONG shape as v19-v23 applies: `snapshot_from_dict` marks
#     such a snapshot's `the stale 'castxml_var_access' fact family (model.snapshot_reliability)`
#     False so `diff_symbols._diff_var_access` declines to trust it, instead
#     of reporting a false `VAR_ACCESS_WIDENED` for every private/protected
#     static member purely from a tool upgrade.
#   25 — G31 Phase C continued: `AbiSnapshot.typedefs_qualified`, a
#     fully-qualified-name-keyed twin of `typedefs` populated by both header
#     backends, added to close the bare-name collision gap documented in
#     AGENTS.md's "Known gaps" (two member typedefs sharing a bare spelling
#     in different classes/namespaces silently overwrote one another in
#     `typedefs`). Needs no reliability flag, unlike v19-v23 above: an empty
#     dict is not "real but wrong" here the way a blanket `False`/`None`
#     scalar was for those facts — a pre-v25 snapshot's empty
#     `typedefs_qualified` is exactly the same value a v25+ snapshot with no
#     typedefs at all would carry, and every consumer already treats the
#     unqualified `typedefs` dict as the fallback source of truth, so
#     "empty" degrades cleanly to "no extra qualified-identity data
#     available" rather than being misread as a real fact.
#   26 — ADR-063 Phase 0: `Fact[T]` siblings for `RecordType.bases_fact`/
#     `virtual_bases_fact`/`vtable_fact`/`vptr_offset_bits_fact` and
#     `Param.is_va_list_fact` — see `storage/fact_codec.py`.
#   27 — `Function.is_compiler_generated`: closes the castxml L4 extractor
#     bug documented in AGENTS.md's "PR C" known-gaps entry, where a
#     compiler-synthesized implicit special member (or a synthesized
#     `operator=`, which castxml gives a real-looking Itanium mangled name)
#     leaked into the L4 source-ABI extractor's reachable declaration
#     surface as if it were genuine public API. Needs no reliability flag,
#     unlike v19-v23: `None` (a pre-v27 snapshot's default) is exactly
#     "not captured", never a real-but-wrong scalar — `entity_from_
#     function`'s own `api_relevant` exclusion only fires on a confirmed
#     `True`, so an older snapshot degrades cleanly to today's (buggy)
#     inclusive behavior rather than being misread as "confirmed
#     user-written".
#
# Reading an OLDER snapshot (the direction every CI baseline actually hits —
# a baseline is committed once and outlives however many abicheck pin bumps
# happen before it's next regenerated) used to be entirely silent whenever it
# degraded one of the `*_facts_reliable` flags above: the flag itself was set
# correctly, but nothing surfaced that fact to whoever was reading the
# comparison. `snapshot_from_dict` now emits a `UserWarning` naming exactly
# which flags got degraded, once, at load time — but only when the version
# gap actually degraded something; a trivial one-version-behind snapshot that
# doesn't hit any producer-specific threshold above stays silent, since every
# CI baseline is *always* some number of versions behind and warning
# regardless of relevance would just be noise.
# Note: schema_version 57 was briefly emitted by PR #1486 (SemanticIR function
# signature/declaration facts persisted inside a "version": 3 semantic_ir
# document) and then reverted -- those facts are a comparison-time projection
# re-derived from the declarations, never persisted (one-semantic-pipeline.md,
# 6B closure). No release carried it; this build refuses a v57 document as
# newer than itself, so re-dump one. The next real bump used 58, never
# reusing 57, so a stray v57 document can never be read as a different shape
# (its "version": 3 semantic_ir is still refused by storage/semantic_ir_codec.py).
# v71 persists Param.trivial_for_calls_fact in declarations v5.
# v72 records Clang function constexpr status. Older declarations retain unknown.
SCHEMA_VERSION: int = 72
# v70: this PR's two additions, both carried by the declarations section v3 (its v2->v3 migration, storage/dto_declarations_migration.py): every ABI fact (Fact[AbiFundamental]) persists its indirection kind (none/pointer/reference; absent reads as none), and Function.return_by_value_fact persisted (Fact[bool], storage/fact_codec.py) -- whether a function's return type is a record passed by value, read by castxml from the declared type graph (extract/headers/castxml/return_by_value.py). Written only where a producer determined it, so every other function encodes exactly as v69; a pre-v70 snapshot loads it as unset, which never fires the SysV return-convention check. A pre-v70 reader would silently drop the fact, hence the bump. v69: Param/TypeField/Variable.type_abi_fact and Function.return_type_abi_fact persisted (Fact[AbiFundamental], storage/fact_codec.py, model/abi_fundamental.py) -- the ABI fact (encoding class, size, alignment, vector lanes) of a slot whose type is a fundamental, enum, _Atomic or vector of one, so a retype between ABI-identical types can read as a source-level change instead of a break. The same fact is also persisted on each DWARF layout member, ``dwarf.structs[*].fields[*].type_abi_fact`` (and ``struct_odr_conflicts`` variants), i.e. ``FieldInfo.type_abi_fact`` read from the member DIE by extract/dwarf_abi_fact.py: the depth projection rebuilds a TypeField from that layout (compare/debug_layout_view.py), and without the fact a projected field retype stayed a type_field_type_changed where a binary-only dump reads abi_equivalent_type_changed. Written only where a producer determined it, so every other snapshot encodes exactly as v67; a pre-v69 snapshot loads the facts as unset, and an unset fact never proves two slots equal. A pre-v69 reader would silently drop the facts and read the retype as a break, hence the bump. v68 is ADR-080's (AdvancedDwarfMetadata.extraction, below); this change takes 69 after that merge, so the v68 entry is unchanged. v68: AdvancedDwarfMetadata.extraction persisted as the document's dwarf_advanced.extraction key (ADR-080, AdvancedExtractionStatus: not_run | completed | failed) -- how the advanced-DWARF extraction that produced the block ended. Written only when the status is recorded (a DWARF dump always records completed or failed), so an unrecorded status (BTF/CTF/PDB, a hand-built object) and every other snapshot encode exactly as v67. A pre-v68 document, or a v68 one without the key, decodes to unrecorded, and the reader keeps the payload inference (advanced_facts_collected) for it -- never reading it as completed. A pre-v68 reader silently drops the key and reads that same inference, so it is no less correct than before; the bump is for the reader that does see the status. Digests of DWARF-derived snapshots change once at this bump (ADR-080 D3, maintainer-accepted), and snapshot caches keyed by schema version invalidate once. v67: AbiSnapshot.live_preprocessor_hidden persisted as the document's live_preprocessor_hidden key ({guard macro: [function names]}, the -E -dD branch scan of extract/headers/preprocessor_branches.py) when a run made one. Written only when the scan ran, so every other snapshot encodes exactly as v66; an absent key reads as None (no scan), which is what a pre-v67 document always reads as. Without it a stored snapshot cannot attribute an undeclared export to the guard macro its declaration sits under, so the same baseline read live and read stored disagreed on the census. A pre-v67 reader would silently drop the key, hence the bump. v66: MachoMetadata.weak_dependent_libs persisted (list[str] | None, LC_LOAD_WEAK_DYLIB install names, kept apart from dependent_libs) as weak_dependent_libs_fact (Fact[list[str] | None], storage/fact_codec.py, ADR-063 Phase 5) -- the release dependency graph needs the weak loads a Mach-O member records. Written only on a Mach-O snapshot, so every other snapshot encodes exactly as v65; a pre-v66 snapshot decodes the fact as NOT_COLLECTED (not captured -- never "no weak loads"), and the release report then marks that side's dependency facts incomplete rather than reading the hard dependency list as the whole of them. A pre-v66 reader would silently drop the fact and read a weak-linked library as absent, hence the bump. v65: Function/Variable.explicit_instantiation_fact persisted (Fact[ExplicitInstantiation], storage/fact_codec.py) -- whether the old header spelled a template instance explicitly (extern template / template instantiation / explicit specialization) or it is implicit (ABSENT), read by the clang header backend from its text AST (extract/headers/clang/explicit_instantiation.py). Written only when a clang run read it, so every other declaration encodes exactly as v64; a missing key reads as NOT_COLLECTED at v65 and above and as unset below. A pre-v65 reader would silently drop the fact and read an explicit instance as implicit, the path that keeps the export-loss verdict, hence the bump. v64: Function.template_param_defaults_fact persisted (Fact[tuple[str | None, ...]], ADR-085 D1 for a function template) -- the spelled default of each template parameter of a FunctionTemplateDecl's pattern, in declaration order. Recorded by the clang header backend only (castxml does not record it: UNKNOWN). Written only when captured, so every other function encodes exactly as v63; a missing key reads as NOT_COLLECTED at v64 and above. A pre-v64 reader would silently drop the defaults and read the pattern as defaultless, hence the bump. v63: AbiSnapshot.template_default_header_scan persisted (bool | None, ADR-085 D3) -- whether a castxml-parsed public header declares a class/function template parameter with a default argument (extract/headers/template_default_scan.py). Written only when a castxml run scanned, so every other snapshot encodes exactly as v62; a pre-v63 snapshot loads it as None (no scan ran -- never "no default declared"), and the assurance rollup then reports no castxml gap for it, as before. A pre-v63 reader would silently drop the scan and read a castxml run as clean, hence the bump. v62: RecordType.template_param_defaults_fact persisted (Fact[tuple[str | None, ...]], storage/fact_codec.py, ADR-085 D1) -- the spelled default of each type parameter of a class-template pattern, in declaration order (None for a parameter with no default). Recorded by the clang header backend only (castxml does not record it: UNKNOWN). Written only when captured, so every other record encodes exactly as v61; a missing key reads as NOT_COLLECTED at v62 and above and as unset below, and an UNKNOWN side never compares equal to a recorded side (the ADR-085 D2 detector in compare/template_param_defaults.py). A pre-v62 reader would silently drop the defaults and read the pattern as defaultless, hence the bump. v61: RecordType.specialization_declared_fact persisted (Fact[bool], storage/fact_codec.py) -- whether a class-template specialization record was declared by its own class-head (True: explicit or partial specialization) or instantiated from the primary template (False), read by castxml from the declaring header line (extract/headers/castxml/specialization.py). Written only when determined, so every other record encodes exactly as v60; a missing key reads as None at every version, which keeps the existing type_removed path (compare/template_instance_absence.py). A pre-v61 reader would silently drop it, hence the bump. v60: Function.is_inline_fact persisted (storage/fact_codec.py) -- ADR-063 Phase 5's twelfth batch, closing the last case-(a) field (is_inline, guarded by the stale 'inline' family, ADR-081). Written for every declaration a producer captured, so a snapshot's JSON gains one key per function and nothing else changes. A pre-v60 document has no such key and decodes through the legacy presence bridge, so its availability is still decided by the v53 'inline' threshold. A pre-v60 reader would silently drop the sibling and fall back to the bare bool, hence the bump. v59: ExtractionContract.header_canonical persisted (ADR-082) -- the canonical (sorted) header identity sequence a dump proved its declarations equal to (extract/header_order_witness.py). Written only when proven, so a snapshot without it encodes exactly as v58; a pre-v59 snapshot loads it as None (not proven -- the declared order keeps governing comparison). A pre-v59 reader would silently drop the proof and refuse a reorder it could have accepted, hence the bump. v58: ElfSymbol.version_binding persisted (model/elf_facts.ElfVersionBinding) -- whether an export with an empty `version` is bound to the library's VER_FLG_BASE definition ("base", what objdump -T prints as Base) or carries no version at all ("unversioned"), which `version == ""` alone conflated, so cross_source_checks' unversioned_exported_symbol flagged every base-API symbol of a versioned library (known gap, fixed). Written only where `version` cannot say it: absent decodes as "named" when `version` is set and "unknown" otherwise (snapshot_platform_blocks.elf_symbol_binding), so a pre-v58 snapshot never guesses either way and a snapshot without the facts encodes exactly as v56. A pre-v58 reader would silently drop them, hence the bump. v56: ElfSymbol.code_hash persisted -- a BLAKE2b-128 digest of each exported STT_FUNC symbol's code bytes, computed at dump time (extract/elf_code_hash.py) so the fingerprint rename detector can confirm a same-size rename and break a same-size tie. Written only when computed, so a snapshot without hashes encodes exactly as v55; a pre-v56 snapshot loads every hash as "" (not hashed), and the detector then behaves exactly as before. A pre-v56 reader would silently drop them, hence the bump. v55: AbiSnapshot.public_header_identifiers persisted (ADR-063 2026-10-01 amendment) -- every identifier token the public header set's raw text spells, every preprocessor branch included, comments/literals stripped (extract/public_header_identifiers.py), as a sorted JSON list. Written only when captured, so a snapshot without it encodes exactly as v54; a pre-v55 snapshot loads it as None (not captured -- never "the headers spell nothing"). The --contract public evaluator reads it to decide closed_domain_no_commitment for an undeclared export; without it the decision stays UNKNOWN_UNRESOLVED. A pre-v55 reader would silently drop the index, hence the bump. v54: Param/TypeField/Variable.type_identities_fact and Function.return_type_identities_fact persisted (Fact[tuple[str, ...]], storage/fact_codec.py) -- the exact qualified names of the records/enums a header backend resolved each type slot to (castxml only today: extract/headers/castxml/type_resolution.type_identities), since the slot's own spelling is the bare source text and cannot say which of two same-leaf records (ns1::Cache/ns2::Cache) it names. Written only when captured, so a snapshot from any other producer encodes exactly as v53. A pre-v54 snapshot loads every one as None, and a v54 document without the key (any non-castxml producer) as NOT_COLLECTED; policy/public_surface_closure's exact walk then behaves exactly as before. A pre-v54 reader would silently drop them, losing the confirmation they give the public contract domain, hence the bump. v53: SemanticIR record occurrences carry layout facts (ADR-063 6B record-layout cohort) -- CanonicalEntity.size_bits/alignment_bits, written for a TYPE occurrence only, inside a semantic_ir document now stamped "version": 2 (storage/semantic_ir_codec.py). A pre-v53 IR (no "version" key) decodes those facts as NOT_COLLECTED with a legacy diagnostic, and the load path fills them from the snapshot's own RecordType of the same EntityId (model/semantic_ir_record_layout.py) -- so a stored baseline reaches the migrated TYPE_SIZE_CHANGED/TYPE_ALIGNMENT_CHANGED detector with the layout it recorded. A pre-v53 reader would silently drop the new facts, hence the bump. v52: AbiSnapshot.extraction_scope persisted (ADR-075 D1/D2, target-ownership plan Phase 2) -- the ownership rules (target roots relative to the project root, named dependency roots, private headers/namespaces), dependency_evidence ("full" only) and a reserved prefilter a header-derived snapshot's declarations were classified under, with a fingerprint, the classifier's diagnostics, and each Function/Variable/RecordType/EnumType's ownership_fact (owner, contract, rule id) as an interned decisions table plus one index per declaration (-1 = unclassified). Declaration lists themselves encode exactly as v51. A pre-v52 snapshot loads with extraction_scope=None (unrecorded -- never read as "full") and every ownership_fact unset (unknown -- never guessed); comparability.check_contracts_comparable's extraction-scope check decides what such a pair may do. v51: DwarfMetadata.struct_odr_conflicts/enum_odr_conflicts/odr_conflicts_observed persisted (evidence-entity-model Phase 2) -- the further, layout-distinct definitions another CU gave a name DwarfMetadata.structs/enums already holds, which the debug-type join (compare/debug_type_join.py) reports as ambiguous instead of trusting the first. Written only when the DWARF CU walk looked for them (or found one), so a snapshot with no such walk encodes exactly as v50. A pre-v51 snapshot loads with odr_conflicts_observed=False: its empty conflict maps mean "not looked for", never "none exist". No other field changed. v50: the persisted header/L5 source graph (AbiSnapshot.surface_graph / build_source.source_graph) now uses the evidence-entity-model invariant-I1 node ids -- SourceGraphSummary.schema_version 3: a C-linkage declaration keyed on its linker name, an identity-less entity (a castxml constructor/destructor placeholder, an unmangled overload, a type spelling two declarations share) as an explicit unresolved:// node, a flat-path type by its qualified name, and a persisted identity_aliases map. A pre-v50 snapshot still loads unchanged (its graph keeps SourceGraphSummary.schema_version 2); compare.source_graph_identity_scheme.source_graph_identity_mismatch then reports the L5 graph layer of a v2-vs-v3 pair as not compared instead of diffing mismatched ids. No other field changed. v49: AbiSnapshot.surface_graph persisted in the compact, interned, columnar graph-table encoding (storage/graph_table_codec.py; evidence-entity-model Phase 5b) instead of SourceGraphSummary.to_dict()'s per-entity objects, and without the derived fields the decoder never read back (indexes, resolved, conflicts, occurrences). A pre-v49 graph (no `encoding` key) still decodes through SourceGraphSummary.from_dict exactly as before. A pre-v49 reader cannot read a v49 graph, hence the bump; v48: AbiSnapshot.excluded_header_matching persisted -- which rule the recorded exclusion patterns were matched by ("glob" for native `--exclude-header`, fnmatch plus a `*/<pattern>` try; "exact" for a descriptor's `<skip_headers>` basename-or-path membership). The same pattern text is not the same scope under both: `include/foo.h` excludes `/pkg/include/foo.h` natively and keeps it through a descriptor, so recording the text alone let the ADR-050 comparability gate accept two snapshots covering different surfaces. Absent on a pre-v48 snapshot, which loads as "unknown" -- NOT as "glob". v47 already recorded a descriptor's *exact*-matched `<skip_headers>` alongside the native fnmatch ones, so assuming fnmatch for a mode-less snapshot would let a baseline holding `include/foo.h` compare clean against a native glob snapshot that excluded a different set of headers. An unrecorded rule is refused rather than guessed; a mode-less snapshot carrying no patterns is unaffected, since there is nothing for a rule to have matched. v47: AbiSnapshot.excluded_header_patterns persisted -- the `--exclude-header PATTERN` values a snapshot was dumped under. The parsed surface is narrower than the operand names and nothing else recorded that, so a stored baseline dumped with an exclusion, compared later against a full dump of the same library, reported every declaration the excluded header carried as appearing out of nowhere. Absent on a pre-v47 snapshot, which loads as the empty tuple -- correct for every such snapshot, since the flag did not exist; v46: Function/Variable.declared_in_headers_fact/in_public_contract_fact/binary_exported_fact persisted (storage/fact_codec.py) -- the split of the three independent facts Visibility conflated (a declaration exists in the parsed headers; it belongs to the promised public contract; a binary symbol is exported), see model/surface_facts.py and the Visibility.PUBLIC entry in docs/contribute/known-gaps.md. Missing on a pre-v46 snapshot, which model/surface_facts.py resolves by deriving each fact from the stored `visibility` value as a PARTIAL, diagnostic-stamped reading -- never as a confirmed negative, so a headerless snapshot still reads "declaration not established" rather than "no declaration"; v45: Param.kind_fact persisted (storage/fact_codec.py) -- ADR-063 Phase 5's eleventh batch, closing the last case-(a) field the "field-by-field conversion complete" v41 note missed: Param.kind was never flagged as availability-ambiguous (neither header-AST backend had ever set it to anything but the dataclass's own resting ParamKind.VALUE, so nothing about it looked wrong by inspection until diff_symbols._params_differ's raw kind comparison was found to fabricate FUNC_PARAMS_CHANGED whenever a header-derived snapshot was compared against a DWARF-derived one of the identical library). Guarded by the stale 'param_kind' fact family (model.snapshot_reliability); v44: AbiSnapshot.header_only persisted (workstream F "Header-only comparison" S1) -- the explicit marker for a snapshot built by the binary-less header-AST dump path; missing on a pre-v44 snapshot loads as False, matching every prior snapshot's implicit "this has a binary, or is a pre-existing source-only dump" status; v43: Variable.is_static persisted (PR #1024 review fix -- closes the plain-C/extern-"C" same-named static-vs-external variable identity collision `tu_merge._variable_key`'s own docstring long documented as a known, accepted limitation; missing on a pre-v43 snapshot loads as False, matching every prior reader's implicit assumption since the field did not exist); v42: ADR-062/063 Phase 8 (redesign) -- the on-disk wire format itself changed (snapshot_to_json() now writes storage.sectioned_document's single-file sectioned envelope instead of a flat document), not just a field. Bumped specifically so a pre-Phase-8 reader (whose own SCHEMA_VERSION was already 41) hits the ">SCHEMA_VERSION and >=_MIN_SCHEMA_VERSION_REQUIRING_HARD_REJECTION" hard-rejection path below instead of silently reading every top-level field as absent/empty -- a same-numbered envelope change would have given that reader no signal at all (Codex review, fresh evidence). This build itself reads the envelope transparently regardless of version, per snapshot_from_dict's own is_sectioned_document check; v41: Param.is_restrict_fact and Variable.access_fact persisted (storage/fact_codec.py) -- ADR-063 Phase 5's field-by-field conversion complete; v40: Function/Variable/RecordType/EnumType.deprecated_fact and EnumType.is_scoped_fact persisted (storage/fact_codec.py); v39: TypeField.is_const_fact/is_volatile_fact/is_mutable_fact persisted (storage/fact_codec.py); v38: AbiSnapshot.semantic_ir + semantic_ir_conflicts persisted (storage/semantic_ir_codec.py); v37: ElfMetadata.dynamic_flags_fact/has_init_fact/has_fini_fact, PeMetadata.delay_imports_fact, MachoMetadata.rpaths_fact persisted (snapshot_platform_blocks.py/storage/fact_codec.py); v36: AbiSnapshot.ast_resolved_standard_fact persisted (storage/fact_codec.py); v35: Function.contract_attributes_fact/is_explicit_fact/is_hidden_friend_fact/source_header_fact/is_variadic_fact/exception_spec_fact/is_override_fact/hidden_friend_owner_fact/elf_binding_fact/is_compiler_generated_fact persisted (storage/fact_codec.py); v34: Variable.source_header_fact/alignment_bits_fact/elf_binding_fact persisted (storage/fact_codec.py); v33: EnumType.qualified_name_fact/source_header_fact persisted (storage/fact_codec.py); v32: RecordType.is_abstract_fact/data_size_bits_fact/is_standard_layout_fact/is_trivially_copyable_fact/qualified_name_fact/source_header_fact persisted (storage/fact_codec.py); v31: typedef/constant entity_id sidecars persisted (storage/entity_id_codec.py); v30: RecordType.is_final_fact persisted (storage/fact_codec.py); v29: AbiSnapshot.surface_graph persisted (storage/surface_graph_codec.py); v28: entity_id carrier persisted (storage/entity_id_codec.py).

# ADR-062 D19 -- the global version is reserved for envelope and wire
# changes. A new optional fact is a declared extension fact
# (`storage/extension_fact_catalog.py`) and bumps nothing. Every bump past
# `SCHEMA_BUMP_RULE_BASELINE` needs a row here saying which kind of change it
# is and why the change cannot be an extension fact;
# `scripts/schema_bump_gate.py` (ai-readiness `schema-bump-reason`) fails a
# bump without one. Rows stay literal so the gate can read them without
# importing abicheck.
#
# kind "envelope": the document's own shape changes (top-level keys, the
#   section set or layout, compression or framing), so an older reader
#   cannot even locate the facts it knows.
# kind "wire": an existing field's encoding or meaning changes, so an older
#   reader would misread a value it believes it understands -- not merely
#   miss a new one.

#: The last version allocated before ADR-062 D19 (2026-11-03).
SCHEMA_BUMP_RULE_BASELINE: int = 69


@dataclass(frozen=True)
class SchemaBump:
    """Why one ``SCHEMA_VERSION`` bump is not an extension fact."""

    kind: str  # "envelope" | "wire"
    why_not_extension: str


#: ``version -> SchemaBump`` for every bump after the baseline.
SCHEMA_BUMP_REASONS: dict[int, SchemaBump] = {
    72: SchemaBump(
        kind="wire",
        why_not_extension="Per-function constexpr is read by the declarations codec. An older reader would drop it and silently omit a source API break when comparing stored declarations.",
    ),
    71: SchemaBump(
        kind="wire",
        why_not_extension="Parameter call triviality is decoded inside each declarations-section parameter. Older readers drop the field and cannot evaluate transitions.",
    ),
    70: SchemaBump(
        kind="wire",
        why_not_extension=(
            "Function.return_by_value_fact is a declaration-level Fact[bool] on the "
            "declarations section, decoded by the declarations section codec. A "
            "reader below v70 would drop the key and read every function as unset, "
            "silently disabling the by-value return-convention check, so it cannot "
            "be an extension fact."
        ),
    ),
}


# Schema version at which CastXML field CV facts became reliable (see v9 above).
_MIN_SCHEMA_VERSION_FOR_CV_FACTS = 9

# Schema version at which the direct-clang backend's deprecated/is_scoped
# facts became reliable (see v19 above).
_MIN_SCHEMA_VERSION_FOR_CLANG_DEPRECATION_FACTS = 19

# Schema version at which the direct-clang backend's TypeField.default facts
# became reliable (see v20 above).
_MIN_SCHEMA_VERSION_FOR_CLANG_FIELD_INITIALIZER_FACTS = 20

# Schema version at which the direct-clang backend's RecordType.vtable/
# vptr_offset_bits facts became reliable (see v21 above).
_MIN_SCHEMA_VERSION_FOR_CLANG_VTABLE_FACTS = 21

# Schema version at which the direct-clang backend's Param.is_restrict facts
# became reliable (see v22 above).
_MIN_SCHEMA_VERSION_FOR_CLANG_RESTRICT_FACTS = 22

# Schema version at which the direct-clang backend's Param.is_va_list facts
# became reliable (see v23 above).
_MIN_SCHEMA_VERSION_FOR_CLANG_VA_LIST_FACTS = 23

# Schema version at which the castxml backend's Variable.access facts
# became reliable (see v24 above).
_MIN_SCHEMA_VERSION_FOR_CASTXML_VAR_ACCESS_FACTS = 24

# ADR-050 D1 — the schema version at which a verdict-blocking field
# (``AbiSnapshot.contract``) was first introduced. This constant only takes
# effect inside code that already contains this guard (this commit onward);
# it cannot retroactively make an already-released, pre-this-commit reader
# (whose own code simply doesn't have this check) hard-reject — that reader
# falls through to its old warn-and-continue path regardless of what this
# constant says (Codex review, PR #624; see the v14 note above for the full
# scope of what this guard can and cannot protect). Within code that DOES
# contain this guard, ``snapshot_from_dict`` raises IncompatibleSnapshotSchemaError
# whenever the snapshot's version is BOTH newer than this reader's own
# SCHEMA_VERSION AND at or above this threshold — not merely "this reader
# predates the threshold," which would stop protecting the moment a reader's
# own SCHEMA_VERSION reaches it.
_MIN_SCHEMA_VERSION_REQUIRING_HARD_REJECTION = 14

# Numbers once written and then reverted (see the v57 note above SCHEMA_VERSION):
# refused outright, since a reader at or past them would otherwise read such a
# document as the unrelated shape the number now names.
_RETIRED_SCHEMA_VERSIONS: frozenset[int] = frozenset({57})
