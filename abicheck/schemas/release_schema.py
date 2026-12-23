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

"""The directory/package release JSON envelope's own schema version.

Split out of :mod:`abicheck.schemas` (PR #1195), which sits at its
`architecture/debt.yaml` ``no_growth`` baseline: adding this envelope's 1.1
note would have grown it, and the sanctioned remedy is to move a
responsibility out rather than trim the note to fit. This envelope is a
real one -- `compare`'s directory/package fan-out document, versioned
independently of the per-comparison report and of `scan` -- so its constant
and its version history are a responsibility, not a stray constant.

Re-exported from :mod:`abicheck.schemas`, so every existing importer and
``schemas.current("release")`` are unaffected. A dependency-free leaf: it
imports nothing, which is what lets the package re-export it without a
cycle.
"""

from __future__ import annotations

__all__ = ["RELEASE_SCHEMA_VERSION"]


#: SemVer-style (MAJOR.MINOR) version of the directory/package release JSON
#: envelope (`compare-release`'s per-run document,
#: ``report.release_document.release_json_document``).
#:
#: 1.0 -- introduced (Codex review, findings-fixes round 11): this document
#:       had no schema-version field at all before this constant, so a
#:       consumer could not tell a release document predating the
#:       ``compatible_additions`` correction (report schema 4.0: additions
#:       only, excluding ``quality_issues``) apart from one written after
#:       it -- both used the identical field name under two different
#:       meanings. A document with no ``release_schema_version`` key
#:       predates this constant and may carry either meaning depending on
#:       which abicheck version produced it, with no reliable way to tell
#:       from the payload alone; 1.0+ always carries the corrected value.
#: 1.1 -- PR #1195 (Codex review, P2): every ``libraries[]`` entry gains an
#:       always-present ``evidence_contract_error_contribution`` integer --
#:       ADR-064's exit-7 axis for the member (``0``, or ``7`` when an
#:       explicit ``--depth build``/``--depth source`` pin was not reached
#:       by a live side's own evidence). Additive and unconditional: it is
#:       written for every member of every release document, ``0`` for the
#:       runs that never pinned a rung, which is why the shape change needs
#:       a version signal even though no existing field moved. The same
#:       release's ``exit`` block carries the aggregated value under the
#:       identical key, and ``run_outcome.operational`` reads
#:       ``evidence_contract_error`` when it is nonzero. A pre-1.1 consumer
#:       reads nothing differently; one that wants the axis feature-detects
#:       the key or requires >= 1.1.
#: 1.2 -- Codex review, P2 (PR #1221 follow-up): the declared-deployment-
#:       floor contract's content digest, ``env_matrix_source_sha256`` --
#:       the same field the scalar ``compare`` report (schema 4.2) and the
#:       ``--no-baseline`` audit report already carry under this identical
#:       name, for the identical ``EnvironmentMatrix``/``.abicheck.yml``
#:       ``deployment:`` contract. Present on both a ``libraries[]`` entry
#:       (mirroring what a standalone `compare` of that pair would report)
#:       and, once, on the release envelope itself (since ``env_matrix`` is
#:       threaded identically to every library in one release fan-out, so
#:       every entry that carries the key carries the identical digest) --
#:       omitted entirely, never ``null``, from both when this release's
#:       candidate declared no ``deployment:`` contract at all. A pre-1.2
#:       consumer reads nothing differently; one that wants the field
#:       feature-detects the key or requires >= 1.2.
#: 1.3 -- ADR-071 (release analysis-assurance fold): a top-level
#:       ``analysis_assurance`` block (the fold over every compared member:
#:       its own ``schema_version``, the aggregate ``status``, the member and
#:       incomplete-member counts, the ``0``/``1`` ``exit_contribution``, and
#:       the named ``incomplete_members`` rows), plus
#:       ``analysis_assurance_status``/``analysis_assurance_notes``/
#:       ``analysis_assurance_exit_contribution`` on each ``libraries[]``
#:       entry, and the canonical **top-level**
#:       ``analysis_assurance_exit_contribution`` (the exact sibling of
#:       ``contract_coverage_exit_contribution``, and the key report schema
#:       2.40 defined for this axis) -- emitted on the release document and on
#:       ``--output-dir``'s ``summary.json`` alike, because that top-level key
#:       is what ``workflows.aggregate.report_gate._analysis_assurance_exit`` and the
#:       composite Action's ``gate_mode: deferred`` path read. Emitting the
#:       floor only inside ``exit``/``analysis_assurance`` left both reading
#:       ``0`` for a run whose real exit was ``1`` (Codex security review,
#:       P1). The fold block carries ``notes`` -- one flat, member-attributed
#:       list in the same shape a scalar ``analysis_assurance.notes`` has --
#:       because that is the key the composite Action's ``assurance_notes``
#:       query reads to name what fell short; without it a release run reported
#:       ``ANALYSIS_INCOMPLETE`` with no reasons where a scalar one named them. Unlike 1.1's unconditional field, all of these are present
#:       ONLY when ``assurance.require_complete`` was in effect -- the same
#:       "present only when active" convention the ``severity`` and
#:       ``contract_coverage_*`` blocks already follow, and what keeps every
#:       release document produced without the setting byte-identical. The
#:       ``exit`` block's own ``analysis_assurance_contribution`` is not new
#:       (ADR-064 stage 1b already wrote it, always ``0`` on a release); it
#:       can now be nonzero. A pre-1.3 consumer reads nothing differently;
#:       one that wants the block feature-detects the key or requires >= 1.3.
#: - ``1.4`` adds the two ADR-067 disposition ledgers to each ``libraries[]``
#:       entry: ``suppression`` (``file_provided``/``suppressed_count``/
#:       ``suppressed_changes[]``, each naming the rule that hid it) and
#:       ``surface_scope`` (``out_of_surface_count``/``out_of_surface_
#:       changes[]``, each naming its exclusion reason). Both are the
#:       *identical* blocks a single-pair ``compare`` report already carries,
#:       produced by the same two builders (``reporter.disposition_ledger_
#:       blocks``), so a consumer reads one shape at either cardinality.
#:       Before this, a release that suppressed or scoped out its entire
#:       breaking set emitted only counts and echoed the detail to stderr, so
#:       the report artifact itself could not say what had been disposed of
#:       or by which rule (Codex review, PR #1284). Present ONLY when the
#:       setting was in effect -- ``surface_scope`` when scoping ran,
#:       ``suppression`` when a suppression document was supplied or
#:       something was actually suppressed -- the same "present only when
#:       active" convention 1.3's own blocks follow, which keeps every
#:       release document produced without them byte-identical. A pre-1.4
#:       consumer reads nothing differently.
#: - ``1.5`` adds the remaining two ADR-067 dispositions to each
#:       ``libraries[]`` entry, so the release carries the same four a
#:       single-pair ``compare`` report does rather than two of them:
#:       ``build_context_reconciled`` (``count``/``changes[]``, each naming
#:       its ADR-039 reconciliation reason) and ``pattern_modulations`` (the
#:       ADR-027 ledger, each entry naming the ``rule_id`` that reclassified
#:       the finding and why). Both are the *identical* blocks the scalar
#:       report already carries, from the same builders
#:       (``reporter.disposition_ledger_blocks``), so a consumer reads one
#:       shape at either cardinality. Before this, a release whose entire
#:       breaking set was cleared by reconciliation, or demoted by a pattern
#:       rule, rendered a passing artifact naming neither the findings nor
#:       the reasons -- reconciliation is the sharper case, because it needs
#:       no settings at all (no suppression document, no
#:       ``--scope-public-headers``), so the section was absent rather than
#:       merely incomplete (Codex review, PR #1284). Both follow the same
#:       "present only when active" convention as 1.3 and 1.4:
#:       ``build_context_reconciled`` only when reconciliation cleared
#:       something, ``pattern_modulations`` only when a rule fired (ADR-027
#:       is opt-in and off by default), so every release document produced
#:       without them is byte-identical. A pre-1.5 consumer reads nothing
#:       differently; one that wants either block feature-detects the key or
#:       requires >= 1.5.
#: ``1.6`` adds each member's scalar-parity ``review_groups`` and
#: ``result_counts`` blocks; both are additive and presentation-only.
#: - ``1.7`` adds the change-versus-inventory split at both cardinalities:
#:       ``libraries[].change_inventory`` (the *identical* block, from the
#:       identical computation, that a scalar ``compare`` report carries as
#:       ``summary.change_inventory``) and the release fold
#:       ``change_inventory`` (``report/release_change_inventory.py``).
#:       Additive: every existing counter keeps its documented meaning, so a
#:       pre-1.7 consumer reads nothing differently. The member block closes
#:       a real discrepancy -- the fan-out already computed
#:       ``build_summary(result)`` and copied two of its fields, leaving the
#:       inventory behind, so a release whose displayed "risk" was entirely
#:       standing hygiene could not say so the way the scalar report could.
#:       The release fold is members-only and states its own scope
#:       (``members_contributing``/``members_no_comparison_completed``/
#:       ``members_without_inventory``): bundle-coherence and probe-matrix
#:       findings are a different unit over a different operand and are
#:       never folded in, and a member with no completed comparison is
#:       counted rather than summed as zero findings. Absent when no member
#:       carries a block, rather than an all-zero aggregate.
#: - ``1.8`` adds the top-level ``public_surface_reconciliation`` object: the
#:       release's one public contract reconciled against the union of its
#:       members' exports (``report.release_public_surface_section``). It states, per
#:       side, how many public declarations carry an export obligation, how
#:       many the bundle satisfies, which are missing, which are *unresolved*
#:       because a member was unread, the export totals and the
#:       documented/undocumented split; plus the release-level
#:       ``public_not_exported`` findings, the ``shared_findings`` folded out
#:       of the per-library tables (each naming every affected library), the
#:       per-member undocumented-export counts, and the header-acquisition
#:       instrumentation (``acquisitions``/``reuses`` -- one acquisition per
#:       side for an ordinary directory comparison). Two related, additive
#:       per-member changes come with it: a ``libraries[]`` entry gains
#:       ``product_level_findings`` (how many of its findings were folded
#:       into the release section, so an entry whose ``findings`` list is
#:       shorter than its counts is never silently so), and the
#:       whole-product ``public_not_exported`` check no longer runs per
#:       member at all -- a multi-member release reports it once, at release
#:       level, instead of once per member per declaration a sibling
#:       provides. That last part is the one non-additive consequence: a
#:       consumer counting per-member ``public_not_exported`` findings on a
#:       directory comparison will now find them under
#:       ``public_surface_reconciliation.missing_exports`` instead, and far
#:       fewer of them, because the per-member answer was a Cartesian
#:       product (787,833 on a 28-library Intel MKL release). Every other
#:       block is "present only when it states something", following 1.3-1.5.
#:       This entry independently claimed ``1.7`` on the same base
#:       version as the ``change_inventory`` entry above -- a genuine
#:       same-line collision, resolved the way this file's own history
#:       already resolves several (``2.32``/``2.36``/``2.38``/``3.2``
#:       in the per-comparison report's constant): renumber, don't
#:       reuse, rather than discarding either side's change.
#: - ``1.9`` adds ``libraries[].dependencies``: per side (``old``/``new``),
#:       the member's recorded ELF ``DT_SONAME`` (``soname``) and ``DT_NEEDED``
#:       list (``needed``), copied from the member's snapshots
#:       (``report.release_dependency_graph.member_dependencies``). A side
#:       without ELF metadata is absent, and the whole block is absent when
#:       neither side has any -- never an empty list standing in for "not
#:       read". Additive; the HTML release report's dependency graph is drawn
#:       from exactly these facts.
#: - ``1.10`` adds ``comparison_scope.variant_pairing`` (ADR-062 A1.6),
#:       present only when both operands are stored ``ProjectSnapshot``
#:       packages: both packages' ``VariantRef`` sets paired by
#:       ``variant_id``, with declared-coordinate changes reported as a
#:       variant-boundary change distinct from captured drift, and a variant
#:       only one side carries reported as unmatched (never a removal).
#:       Report-only and additive.
#: - ``1.11`` adds ``public_surface_reconciliation.shared_findings[].
#:       attribution``: for a finding about a type, the reporting members
#:       partitioned by whether their own export surface reaches it
#:       (``reaches``/``proven_unreachable``/``unestablished``). Present only
#:       when at least one member's snapshots carried the type;
#:       ``affected_libraries`` is unchanged. Report-only and additive.
#: - ``1.12`` adds ``libraries[].suppression_audit``: the member's
#:       suppression audit (``total_rules``, ``stale_rules``,
#:       ``high_risk_matches[]``, ``expired_rules``, ``near_expiry_rules``),
#:       the *identical* block a single-pair ``compare`` report carries,
#:       from the same builder (``reporter_contract_blocks.
#:       add_suppression_audit``). Before this the release wrote it only to
#:       stderr, so neither the JSON nor the Markdown artifact could say a
#:       rule had gone stale or had hidden a breaking change. Present only
#:       when an audit was attached. Additive.
#: - ``1.13`` adds ``public_surface_reconciliation.missing_exports[].
#:       confidence`` (``high``/``low``), always present: ``low`` marks a
#:       declaration outside the run's declared ``-H`` surface (reached only
#:       through ``#include`` and an include root), whose export obligation
#:       is reported but not established -- the release counterpart of the
#:       member check's narrowing. The same obligations in
#:       ``sides.*.missing_from_bundle``/``unresolved_under_incomplete_coverage``
#:       carry ``outside_declared_surface: true``, present only when true.
#:       Additive; no verdict or exit code changes.
#: - ``2.0`` (ADR-078, BREAKING): every ``libraries[]`` entry's
#:       ``quality_issues`` narrows to exclude informational outcomes
#:       (``INFORMATIONAL_KINDS``), counted in the new always-present
#:       ``informational`` field beside it -- the report schema 6.0 change
#:       applied to the release envelope. The pre-2.0 value is
#:       ``quality_issues + informational``. Each such finding's ``bucket``
#:       reads ``informational`` under a severity setting.
#: - ``2.1`` (#1706) adds to every ``libraries[]`` entry the always-present
#:       ``surface_removals``/``surface_modifications`` counts and a
#:       ``public_api`` block (``added[]``/``removed[]`` public symbols and
#:       ``internal_omitted.{added,removed}`` counts of internal/RTTI symbols
#:       collapsed out of the lists, never dropped -- ADR-067). Additive.
#: - ``2.2`` adds ``libraries[].surface_changes`` (each compared member's
#:       scalar ``surface_changes`` block, the identical one a standalone
#:       ``compare`` of that pair carries) and the top-level
#:       ``surface_changes`` on both the live and the stored operand: the
#:       members' additions, removals and modifications (each entry gaining
#:       a ``library`` key), the aggregate ``counts``, per-member
#:       ``members[]`` counts, and ``library_states[]`` -- every library
#:       present on one side only, with its ADR-065 state (``removed``/
#:       ``added`` only when the inventory proves it; otherwise
#:       ``unselected``, ``expected_not_produced``, ``failed``, ``unproven``,
#:       ``unsupported``, ``ambiguous``, ``declared_absent``, or a support-
#:       promise ``retired``/``introduced``). Always present, possibly empty,
#:       like the scalar report's block. Additive; no existing field moves.
#: - ``2.3`` adds the stored-``BundleFacts`` operand's additive ``release``
#:       block: the live release document (this same schema) built from the
#:       stored comparison, beside the stored document's own unchanged keys.
#:       Fields a stored comparison cannot compute are explicit
#:       ``{"state": "unavailable", "reason": ...}`` markers, never empty values
#:       or absent keys (``type_attribution``, ``unreached_type_disposition``,
#:       ``bundle_evidence`` per library); its receipt is marked
#:       ``effective_config_source: "reconstructed_from_stored_facts"``. The live
#:       document's own content does not change; only this version moves.
#: - ``2.4`` extends ``libraries[].dependencies`` (introduced in 1.9, ELF only)
#:       to PE/COFF and Mach-O members. Each side carries ``format``
#:       (``elf``/``pe``/``macho``) and ``needed``: ELF ``DT_NEEDED``; PE the
#:       import and delay-load DLL names; Mach-O the ``LC_LOAD_DYLIB``,
#:       ``LC_LOAD_WEAK_DYLIB`` and ``LC_REEXPORT_DYLIB`` install names, with
#:       ``soname`` the ``LC_ID_DYLIB`` install name. A side whose snapshot
#:       predates a fact family it needs carries ``incomplete`` naming it.
#:       The block is now always present: a member with no format metadata on
#:       either side carries ``{"state": "not_evaluated", "reason": ...}``
#:       instead of no block, so an absent block never reads as "no
#:       dependencies". A side with no format metadata likewise carries that
#:       ``state``. Additive for ELF documents, except that ``format`` is new
#:       on every side and ``state`` replaces the absent block.
#: - ``2.5`` (BREAKING for the stored ``BundleFacts`` document) retires its flat
#:       ``mode: "bundle_facts"`` shape. A stored comparison's JSON is now the
#:       live release document itself (``release_schema_version`` and every
#:       live key at the top level), with its receipt marked
#:       ``effective_config_source: "reconstructed_from_stored_facts"`` and its
#:       unknown fields as explicit ``unavailable`` markers. Consumers that read
#:       the old keys (``mode``, ``libraries`` as a keyed object,
#:       ``per_library_verdict``, ``old_bundle_facts``, ``new_is_stored``) must
#:       read the live keys instead. The live document's own content is unchanged.
#: - ``2.6`` adds ``libraries[].old_dependency_info``/``new_dependency_info``:
#:       the member's ``--follow-deps`` walk (``nodes``, ``edges``,
#:       ``unresolved``, ``bindings_summary``, ``missing_symbols``), under the
#:       keys and shape a single-pair ``compare --follow-deps`` JSON report
#:       carries. Present only when the walk was requested (``--follow-deps``
#:       or ``deps.follow``) and that side's snapshot carries a graph; absent
#:       otherwise, never an empty graph. Before 2.6 a directory/package
#:       compare did not run the walk at all. Additive.
#: - ``2.7`` adds ``change_counts``, the authoritative entity-by-operation
#:       finding count, on every compared ``libraries[]`` entry and at the
#:       top level: ``{"unit": "findings", "counted": N, "rows": [{"entity",
#:       "removed", "modified", "added"}, ...]}``, ``entity`` a canonical
#:       ``ChangeEntity`` value (or ``Unclassified``). A member's block counts
#:       the findings of its complete pool before any ``output.view``
#:       ``show=`` filter that the comparison established as its own (not
#:       ``persistent``/``resolved``/``not_evaluated``) -- what the same pair's
#:       scalar PR comment counts; the top-level block adds every member's block and the
#:       complete ``bundle_findings``/``matrix_findings`` sets. The PR comment
#:       reads it as an exact rollup; before 2.7 it summarized the finding
#:       lists as a disclosed floor. Additive.
#: - ``2.8`` adds the optional top-level ``baseline_provenance`` block: the
#:       baseline operand's provenance (``source``, ``asset_name``,
#:       ``project_ref``, ``generation``, ``profile``) as the caller asserted
#:       it through ``report.baseline_provenance``, marked
#:       ``asserted_by: "action"`` and ``applies_to: "baseline_operand"``
#:       because the CLI did not verify it. Same shape as the compare
#:       report's schema 6.8 block (``model/baseline_provenance.py``); absent
#:       when the run was given none. Additive.
#: - ``3.0`` (BREAKING) drops the always-``0``
#:       ``exit.crosscheck_promotion_contribution`` key and the
#:       ``promoted_crosscheck`` exit reason with the retired ``--crosscheck``
#:       promotion; same change as the compare report's schema 7.0.
#: - ``3.1`` adds the optional top-level ``delta_baseline`` block: whether
#:       this report is the gate or the delta comparison of a root-Action
#:       ``delta-baseline`` pair, the base-snapshot ``outcome``, ``base_sha``,
#:       ``branch``, (``resolved`` only) the ``snapshot_sha`` whose stored
#:       snapshot was used, and (delta only) the gate's verdict, asserted through
#:       ``report.delta_baseline``. Same shape as the compare report's schema
#:       7.3 block (``report/delta_baseline.py``); absent when the run was
#:       given none. Informational and additive.
#: - ``3.2`` adds ``comparison_scope.failed_member_exit_contribution`` (ADR-065 D8,
#:       the same ``0``/``4`` the ``comparison_scope`` block's siblings carry),
#:       copied off the scope decision that folds into the exit. Additive and
#:       optional: present on a release's ``comparison_scope`` block, which the
#:       release document embeds unchanged; a pre-3.2 consumer reads nothing
#:       differently.
#: - ``3.3`` adds optional consumer_binding for a specified old ELF client.
#: - ``3.4`` adds per-member export evidence and grouped dependency declaration changes.
#: - ``3.5`` adds ``contract_unresolved`` (``{"value", "source"}``) beside
#:       ``contract_coverage_exit_contribution`` on each ``libraries[]`` entry
#:       and at the top level: the resolved ``contract.unresolved`` and the
#:       field provenance of the layer that set it (a ``--config`` file, a
#:       ``kind: contract`` pack, or the built-in default), the same mapping a
#:       compare report's ``contract_context.evaluation_context.
#:       field_provenance`` carries. Additive.
#: - ``3.6`` adds the optional ``compatibility_exit_contribution`` to a
#:       ``libraries[]`` entry whose comparison accepted a break
#:       (``acknowledgments.breaks: accept``): the exit code the member's
#:       remaining findings contribute, where its ``verdict`` still counts the
#:       accepted break. Absent for every other member. Additive.
RELEASE_SCHEMA_VERSION = "3.6"
