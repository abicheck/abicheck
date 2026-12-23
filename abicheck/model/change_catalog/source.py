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


"""ADR-061 D9 taxonomy: source-evidence-level ChangeKind entries.

Facts sourced from the optional L4 (source-ABI replay) and L5 (semantic
source graph) evidence layers: public/private surface reconciliation
between source declarations and the binary's actual export table,
declaration identity (rename/move) tracking across the source graph,
reachability (call-graph, include-graph) facts, and template/inline-
function source-level facts that have no binary-symbol counterpart to
diff directly.

Categorized by which detector module actually produces each kind (verified
against the real ``ChangeKind.X`` construction sites in
``buildsource/source_diff.py``, ``buildsource/source_graph_findings.py``,
and ``buildsource/cross_source_checks.py``/``cross_source_checks_coherence.py`` (excluding
that pair's two build-context-reconciliation kinds, which are ``build.py``'s
-- see that module's own docstring) -- not by which flat
``change_registry_*.py`` sibling an entry happened to live in for pure
line-count reasons before this migration.
"""

from __future__ import annotations

from .observability import observable
from .registry import (
    ChangeEntity,
    ChangeKindMeta,
    ChangeOperation,
    ContractSubject,
    Verdict,
)
from .source_2 import SOURCE_ENTRIES_2
from .source_3 import SOURCE_ENTRIES_3

_B = Verdict.BREAKING
_C = Verdict.COMPATIBLE
_A = Verdict.API_BREAK
_R = Verdict.COMPATIBLE_WITH_RISK
_E = ChangeKindMeta
_ENT = ChangeEntity
_OP = ChangeOperation
_CS = ContractSubject

SOURCE_ENTRIES: list[ChangeKindMeta] = [
    _E(
        "consumer_probe_rejected",
        _A,
        impact="A consumer translation unit compiled against the old headers and was rejected against the replacement.",
        description_template="Consumer probe {name} no longer compiles: {detail}",
        observable_at=(
            observable(
                ("B", "BD"),
                rationale="paired build evidence includes the same compiled consumer probe for both releases",
            ),
        ),
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "api_depends_on_consumer_env",
        _R,
        impact="A public declaration is present under one consumer build "
        "configuration (compiler, language standard, macro set) "
        "and absent under another. Source that compiled on the "
        "library author's machine may not compile on the consumer's. "
        "Detected only when abicheck is given a probe matrix "
        "(snapshots taken under multiple configurations).",
        description_template="{detail} '{name}' is present in configurations {old} but absent in {new}. Consumers compiling under different toolchains see different public APIs.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "build_option_reaches_public_symbol",
        _R,
        impact="A changed ABI-relevant build option feeds a compile unit that "
        "produces an exported public symbol (per the build/source graph). "
        "It localizes a flag-drift risk to the public surface it can affect; "
        "a risk to review, never on its own an artifact-proven ABI break.",
        entity=_ENT.BUILD,
        contract_subject=_CS.BUILD_FACT,
        operation=_OP.MODIFIED,
    ),
    _E(
        "consumer_required_symbol_removed",
        _B,
        impact="A supplied consumer binary needs this symbol, and the new library no longer exports it. That binary fails to load, or crashes at the first call.",
        description_template="Consumer '{name}' requires symbol '{symbol}', which the new library no longer exports",
        # BINARY, not FUNCTION (Codex review, PR #1284): the evidence behind
        # this finding is a consumer's dynamic-symbol table, and
        # `AppRequirements.undefined_symbols` is a bare `set[str]` -- the ELF
        # symbol type is discarded at collection, and the PE/Mach-O paths
        # retain no function/variable discriminator either. A required *data*
        # symbol is therefore indistinguishable from a required function
        # here, so declaring FUNCTION hid such findings from `output.view
        # show=variables` and serialized an entity the evidence does not
        # support. BINARY is the symbol-table-level fallback its exact
        # structural sibling `imported_symbol_removed` already uses.
        entity=_ENT.BINARY,
        contract_subject=_CS.DECLARATION,
        operation=_OP.REMOVED,
    ),
    _E(
        "declaration_coordinates_shifted",
        _C,
        impact="Only the declaration's line or column moved; its name and file are the same. Consumers are unaffected. It is recorded so the source graph does not show it as a removal and an addition.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
        is_informational=True,
    ),
    _E(
        "declaration_identity_reconciled_unresolved",
        _R,
        impact="The source graph matched an old and a new declaration as the same entity, but some detail of its identity differs and it is not clear whether it was renamed or moved. This is not evidence of a break by itself.",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
    ),
    _E(
        "declaration_identity_unchanged",
        _C,
        impact="The source graph matched the old and the new declaration, and nothing about them differs. Consumers are unaffected.",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
        is_informational=True,
    ),
    _E(
        "declaration_identity_reconciled",
        _R,
        impact="The L5 source graph reconciled an old and a new declaration/type "
        "node as the same real-world entity where both the qualified "
        "name and the declaring-file evidence changed together (a "
        "combined rename+move, or a canonical-id/alias match with no "
        "clean rename/move split). Without this reconciliation the "
        "change would show up as an unrelated remove-then-add pair in "
        "the graph diff. Informational: does not by itself indicate a "
        "break.",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
    ),
    _E(
        "declaration_moved",
        _R,
        impact="The L5 source graph reconciled an old and a new declaration/type "
        "node as the same real-world entity that moved to a different "
        "declaring file (same qualified name, unambiguous evidence). "
        "Without this reconciliation the move would show up as an "
        "unrelated remove-then-add pair in the graph diff. Informational: "
        "does not by itself indicate a break.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "declaration_renamed",
        _R,
        impact="The L5 source graph reconciled an old and a new declaration/type "
        "node as the same real-world entity under a new qualified name "
        "(same declaring file, unambiguous canonical-id/alias/structural "
        "evidence — never a bare short-name guess). Without this "
        "reconciliation the rename would show up as an unrelated "
        "remove-then-add pair in the graph diff. Informational: does not "
        "by itself indicate a break — any artifact-level finding for "
        "either spelling stands on its own evidence.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "evidence_required_missing",
        _A,
        impact="A policy require_evidence layer (build context, source ABI, or "
        "source graph) was declared mandatory but is absent from this "
        "compare, so the run is failed rather than passing on a silently "
        "degraded scan. Supply the missing evidence pack or "
        "relax the policy.",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
    ),
    _E(
        "exported_symbol_source_owner_changed",
        _R,
        impact="An exported symbol present in both versions is now declared by a "
        "different file (the file owning its declaration moved in the source "
        "graph — e.g. a public declaration relocated to another header, or "
        "its declaring translation unit changed). The symbol name and "
        "signature are unchanged, so the artifact diff is quiet, but the "
        "declaration behind a stable public symbol moved — a refactor that "
        "can change consumers' include paths, inlining, or introduce an ODR "
        "risk if the old location still declares it. A source-graph risk to "
        "review, never on its own an artifact-proven ABI break.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "generated_header_changed",
        _R,
        impact="A generated public configuration header changed between versions. Generated headers encode build-time configuration into the public API surface, so a change can alter declarations or macro contracts seen by consumers.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "generated_header_reaches_public_api",
        _R,
        impact="A generated file newly participates in the public declaration "
        "closure (it is a public header, or it declares a reachable public "
        "entity). Build-time-generated content now shapes the public API "
        "surface, so its provenance and reproducibility warrant review.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "identity_collision_detected",
        _R,
        impact="Two different declarations ended up under one identity in the source evidence. A source-level finding under this name may be about either of them. It says nothing about the binary.",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
    ),
    _E(
        "include_graph_public_header_drift",
        _R,
        impact="The transitive include closure behind a public header changed "
        "(per the depfile/-M include graph). Consumers may now pull in "
        "different declarations or macros; a source/API risk to review, "
        "never on its own an artifact-proven ABI break.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "odr_source_conflict",
        _R,
        impact="The same type name resolves to different definitions across "
        "translation units (One Definition Rule conflict). Linking or "
        "loading code that mixes the definitions is undefined behavior; a "
        "correctness risk surfaced by comparing per-TU source surfaces.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "odr_type_variant",
        _A,
        impact="One type has divergent definitions across translation units (the L4 "
        "source-replay surface recorded an ODR conflict: the same qualified name "
        "resolves to different per-TU layouts). Linking code that mixes the "
        "definitions is undefined behavior — a consumer compiled against one "
        "layout silently reads a struct laid out the other way. A source/API "
        "break surfaced from one merged snapshot's L4 evidence; never on its own "
        "an artifact-proven shipped-ABI break. Reconcile the conflicting "
        "definitions (usually a macro/flag that changes the type per TU).",
        entity=_ENT.TYPE,
        contract_subject=_CS.DECLARATION,
        operation=_OP.MODIFIED,
    ),
    _E(
        "public_reachability_changed",
        _R,
        impact="A public declaration entered or left the public-API reachability "
        "closure (target → public header → declaration → exported symbol) "
        "between versions. Explains and prioritizes impact derived from the "
        "source graph; never on its own decides an ABI break.",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
    ),
    _E(
        "source_binary_provenance_mismatch",
        _R,
        impact="A large fraction of the source tree's public declarations fail to "
        "map to any exported binary symbol, which strongly suggests the "
        "source checkout does not correspond to the shipped binary (e.g. a "
        "wrong tag/commit). All L4/L5 source findings for this pair are then "
        "untrustworthy; re-check the source out at the binary's build tag. "
        "This is a context risk, never a proven binary break.",
        entity=_ENT.SOURCE,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
    ),
    _E(
        "source_fact_coverage_incomplete",
        _R,
        impact="The L4 source-fact evidence for this comparison is incomplete or "
        "produced by incompatible producers/fact-set versions — a mandatory "
        "fact family (functions, macros, templates, inline bodies, "
        "constexpr values, ...) was 'partial' or 'failed' on one or both "
        "sides, or the old/new fact-set version or producer differ. "
        "Absence of another L4 finding must not be read as "
        "proof nothing changed in that family; treat this pair's other "
        "source-replay findings as unreliable until re-collected with a "
        "consistent, complete fact set.",
        entity=_ENT.ANALYSIS,
        contract_subject=_CS.ANALYSIS,
        operation=_OP.MODIFIED,
    ),
]

SOURCE_ENTRIES.extend(SOURCE_ENTRIES_2)
SOURCE_ENTRIES.extend(SOURCE_ENTRIES_3)
