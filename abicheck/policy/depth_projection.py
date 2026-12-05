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

"""Cap an already-resolved snapshot's evidence to what an explicit ``--depth`` requested.

``workflows.artifact.execute.enforce_requested_depth`` has long enforced
``--depth`` as a **floor**: it fails a run when the resolved evidence falls
short of what was requested. It never enforced a **ceiling** — an input that
is an already-serialized JSON snapshot (or, equivalently, a freshly-resolved
one whose extraction happened to reach further than asked) still carries
every richer fact it embeds, so ``compare old.json new.json --depth binary``
still emits real header-derived findings and can still publish ``BREAKING``
even though only binary-level evidence was requested. That gap is long
documented (``enforce_requested_depth``'s own docstring, and
``docs/contribute/known-gaps.md``'s "``--depth`` is a floor for live
extraction, not a ceiling for a pre-built snapshot" entry) — this module is
the "real, separate design question" that entry named but did not attempt:
"a comparison-time projection — resolve the snapshot as today, then filter
what ``checker.compare()`` is allowed to see down to the requested rung,
keeping the resolved ``AbiSnapshot`` itself untouched."

:func:`project_snapshot_to_depth` is that filter. It is pure (returns a deep
copy; never mutates its argument) and degrades exactly the fact families
:mod:`abicheck.evidence_depth`'s own rank table already gates, mirrored from
the one already-validated reference implementation of this exact idea —
``scripts/check_tier_accuracy.py``'s ``project()``, which the per-tier
accuracy gate runs against a real, if synthetic, labelled corpus. That
function's ``Tier`` axis (L0-L3) is finer than the public ``EvidenceDepth``
ladder (``binary``/``headers``/``build``/``source``, ``BINARY`` covering both
L0 and L1: "no L2 AST", not "no debug info"); this module maps onto the
coarser public ladder a caller actually requests through ``--depth``,
picking L0 or L1 based on whether the structural facts in play are
genuinely DWARF/symbol-sourced — see :func:`_structural_facts_are_dwarf_
confirmed` — so a headers-derived snapshot strips down to L0 (no structural
facts survive at all) exactly the way the reference implementation's own L0
branch does, while a genuinely DWARF/symbols-only one keeps layout/
signatures at ``binary`` the way a real DWARF-informed binary dump would
(Codex review, PR #1020: an earlier version of this module fixed every
``binary``-rung projection to the reference implementation's L1 branch
unconditionally, so a purely header-derived snapshot with no DWARF at all
still carried full ``types``/``enums``/function-signature data through a
``binary``-depth projection and could still emit e.g.
``type_field_type_changed``; a later version kept a *header-derived*
``RecordType`` wholesale whenever DWARF merely confirmed a struct by
*name*, still letting an uncorroborated header-only field-type change
through — see :func:`_structural_facts_are_dwarf_confirmed`'s own docstring
for why ``from_headers`` is now part of the gate, not just
``dwarf.has_dwarf``).

**This decision is made once per COMPARISON, not once per snapshot** (a
later fix — see :func:`project_pair_to_depth`'s own docstring for the
false-positive class an earlier, purely-per-snapshot version of this
module manufactured by picking L0 for one side and L1 for the other).
:func:`project_snapshot_to_depth` still defaults to deciding per snapshot
when called on its own (the only sensible answer with no comparison
partner — e.g. ``dump --depth``'s single-snapshot ceiling), but
:func:`project_pair_to_depth` — every two-sided ``compare_snapshots()``
call site's entry point — computes ONE joint answer for both sides first
and passes it to each side's own projection explicitly, via the
``dwarf_sourced`` keyword both :func:`project_snapshot_to_depth` and the
internal :func:`_strip_header_and_above_evidence` now accept.

**Deliberately in scope** (the same fields the tier-accuracy gate's
validated ``project()`` degrades, plus the ``BuildSourcePack`` L3-L5 split
that synthetic corpus never populates, plus several fields later review
rounds found this module itself needed to close — see below):
``functions``/``variables`` visibility+origin (a ``Visibility.HIDDEN``
— non-exported — declaration is dropped entirely, and a declaration with
no confirmed export-table entry is dropped too, not promoted to
``ELF_ONLY``: see :func:`_strip_header_and_above_evidence`'s own
docstring), ``types``/``enums``/``typedefs`` plus their own
``typedefs_qualified``/``typedef_entity_ids`` identity sidecars (kept
wholesale only when :func:`_structural_facts_are_dwarf_confirmed`, else
fully cleared together — a sidecar left standing after its partner dict was
cleared read as a residual, fully-manufactured TYPEDEF_REMOVED/
TYPEDEF_ADDED all on its own; genuine DWARF-visible struct/enum layout
changes on a header-derived snapshot are still caught independently through
the untouched ``snap.dwarf`` fields, never through these), ``constants``
plus its own ``constant_entity_ids`` sidecar (cleared together
unconditionally, same reasoning), ``python_api``,
``from_headers``, ``semantic_ir`` (kept with DWARF-derived declarations at
the joint structural evidence floor), and ``surface_graph`` (the
header-only semantic graph; since ADR-063 Phase 10 a *pack-less*
snapshot's ``surface_graph`` is also its L5 evidence, so
:func:`project_snapshot_to_depth` drops it below
``source`` too whenever no pack survives), ``contract`` (an ADR-050
``ExtractionContract`` computed from the same header-scope/compile-context
inputs this module discards — left alone, it can still make
``checker.compare()`` raise a scope/profile mismatch error from two sides'
*original* header scopes even though a binary-only comparison was never
going to look at either), ``build_mode``, and ``build_source`` (nulled
below ``build``; degraded to its L3-only ``build_evidence`` —
``source_abi``/``source_graph`` cleared, and their own
``BuildSourceManifest.coverage`` rows demoted to ``NOT_COLLECTED`` so a
report can't still claim that evidence backed this run — between ``build``
and ``source``). Callers that resolve build-info/source packs
*out-of-band* (a real, pre-built pack directory, not embedded inline) must
project or withhold those packs themselves before diffing them — this
module only ever sees what already lives on the snapshot object it was
handed. The native ``compare`` CLI attaches such a pack onto the snapshot
*before* the shared classification projects it
(``cli_buildsource_helpers._with_out_of_band_packs``), so it is capped here
like an embedded one.

**Deliberately out of scope, not silently assumed handled**: platform
container facts (``elf``/``pe``/``macho``/``dwarf``/``dwarf_advanced``
themselves are never cleared — only what they *justify keeping* in
``functions``/``types``/... changes, and what :func:`_exported_symbol_names`
reads back out of them), ``kabi``/``sycl``/``python_ext``/``numpy_capi``,
``dependency_info``, ``fact_provenance``/``ast_*``/entity-id maps, and
``elf_only_mode`` (left exactly as resolved except where the no-DWARF
branch sets it ``True`` itself, matching the reference implementation's
identical choice at its own L0). A future extension of this module's scope
is real, separately-justified work, not a residual of this docstring's own
account.
"""

from __future__ import annotations

import copy
from typing import TYPE_CHECKING

from ..buildsource.model import CoverageStatus, DataLayer, LayerCoverage
from ..compare.debug_type_scope import debug_layout_scope
from ..compare.edge_query import export_table_covered
from ..evidence_depth import DEPTH_RANK
from ..model import ScopeOrigin
from ..model.export_index import build_raw_export_index, default_versioned_names
from ..model.graph_identity import header_declaration_ids
from ..model.surface_facts import is_export_confirmed_absent
from .depth_fact_availability import cleared_facts
from .depth_projection_declarations import (
    binary_level_declarations,
    declared_functions_kept,
    export_only_declarations,
    exported_or_pure_claimed,
    pair_layout_scope,
)

if TYPE_CHECKING:
    from ..buildsource.pack import BuildSourcePack
    from ..model import AbiSnapshot

__all__ = [
    "project_pair_to_depth",
    "project_snapshot_to_depth",
]


def _structural_facts_are_dwarf_confirmed(snap: AbiSnapshot) -> bool:
    """Whether *snap*'s ``types``/``enums``/``typedefs``/function-variable
    signatures are genuinely DWARF/symbol-sourced, not header-parsed.

    Requires both ``snap.dwarf.has_dwarf`` (the same signal
    ``confidence.py``/``analysis_assurance.py`` already use for "does this
    snapshot have debug info" — not restated, reused) **and**
    ``not snap.from_headers``. ``AbiSnapshot.from_headers``'s own field
    comment states the reason precisely: "DWARF-derived declarations
    populate the SAME functions/types lists [as header-derived ones] but
    must NOT be mistaken for header-level evidence." A header-derived
    ``RecordType``'s numeric *layout* (size/offset) may be backfilled from
    DWARF when the header backend can't compute it itself
    (``dumper_layout_backfill.py``), but its field-level *type spelling*
    stays whatever the header AST parsed — DWARF confirming a struct's
    *name* says nothing about whether that struct's *fields* agree with the
    header's own spelling (Codex review, PR #1020, fourth round — a third
    cut of this module kept a header-derived ``RecordType`` wholesale
    whenever DWARF merely confirmed the struct by name, which still let an
    uncorroborated header-only field-type change through; a per-record
    ``DwarfMetadata.structs``/``.enums`` name check was one level too
    narrow, not a fix). The same reasoning applies to function/variable
    signatures: this codebase's dumper merge process has no per-declaration
    "was this signature confirmed by its own DWARF DIE, or only by
    headers" fact either.

    A genuinely DWARF/symbols-only dump (``from_headers`` is ``False``) has
    no such ambiguity: ``dwarf_snapshot.py``'s own DWARF-only extraction
    path populates ``types``/``enums``/``typedefs``/function-variable
    signatures directly from DWARF DIEs, so every one of those fields is
    real DWARF evidence there, safely kept wholesale. On a header-derived
    snapshot, a real binary-visible struct/enum layout change is still
    caught independently: ``diff_platform._diff_dwarf`` reads
    ``snap.dwarf.structs``/``.enums`` directly, which this module never
    clears, and degrades gracefully with no header model at all ("If the
    header model is absent... fall back to comparing all DWARF types",
    that function's own comment) — function/variable signature changes have
    no such independent DWARF-native detector, a real, separately-justified
    gap (it would need a new per-declaration confirmation fact the dumper
    does not currently record), not a residual of this function's own
    scope. Deliberately does not also probe PE/Mach-O-specific debug
    carriers (PDB, ...) — matching the existing ``confidence.py``/
    ``analysis_assurance.py`` precedent exactly rather than inventing a
    wider, unvalidated heuristic; a real PDB-aware extension is
    separately-justified future work too.
    """
    from ..model.debug_evidence import debug_info_evidence

    return debug_info_evidence(snap).basic and not snap.from_headers


def _exported_symbol_names(snap: AbiSnapshot) -> frozenset[str] | None:
    """*snap*'s raw platform export-table names, or ``None`` with no table at all.

    ADR-063 T7: the "raw export table, default-versioned ELF, Mach-O
    single-underscore-stripped" projection is now canonical
    (``model.export_index.default_versioned_names``, over
    ``model.export_index.build_raw_export_index``'s raw read) — this is a
    thin wrapper preserving this module's own ``frozenset[str] | None``
    signature (``None``, never an empty ``frozenset``, when *snap* carries
    no platform export table at all — a caller must treat "cannot confirm"
    differently from "parsed and confirmed empty," so
    :func:`_strip_header_and_above_evidence` skips this check entirely
    rather than misreading an absent platform block as zero exports).

    A block whose table was never read (a default or parse-failed
    ``ElfMetadata()``) is ``None`` too: its emptiness is not a proven
    absence (I4, ``compare.edge_query.export_table_covered``), and reading
    it as one stripped every declaration from the projected snapshot.
    """
    index = build_raw_export_index(snap)
    if index is None or not export_table_covered(snap, index.platform):
        return None
    return default_versioned_names(index)


def _public_dwarf_scope(
    old: AbiSnapshot, new: AbiSnapshot
) -> tuple[frozenset[str] | None, frozenset[str] | None]:
    """The joint struct/enum name scope ``diff_platform._diff_dwarf`` would
    derive from *old*/*new*'s own (pre-projection) header model -- the same
    :func:`~abicheck.compare.debug_type_scope.debug_layout_scope` call, so
    the pre-scoping below and that detector agree by construction.

    Computed from the ORIGINAL, un-stripped snapshots, before either side's
    ``types``/``enums`` are cleared -- see :func:`_strip_header_and_above_
    evidence`'s own use of this for why a joint, non-DWARF-sourced
    projection needs it precomputed rather than left to be re-derived from
    the (by then empty) projected snapshots. ``None`` for a kind neither
    side's headers declare: nothing to scope by.
    """
    return debug_layout_scope(old, new)


def _strip_header_and_above_evidence(
    snap: AbiSnapshot,
    *,
    dwarf_sourced: bool | None = None,
    dwarf_struct_scope: frozenset[str] | None = None,
    dwarf_enum_scope: frozenset[str] | None = None,
) -> None:
    """Blank every L2+ (header-AST) fact on *snap*, in place.

    ``types``/``enums``/``typedefs`` and function/variable *signatures*
    (return type, params, value) survive wholesale only when *dwarf_sourced*
    (defaulting to :func:`_structural_facts_are_dwarf_confirmed` applied to
    *snap* alone when not given explicitly) — see that function's own
    docstring for exactly why ``dwarf.has_dwarf`` alone is not enough.
    Otherwise every one of those is fully cleared, not merely re-scoped.

    **Why a caller ever passes *dwarf_sourced* explicitly:**
    :func:`project_pair_to_depth` computes ONE joint answer for both sides
    of a comparison rather than calling this per snapshot independently —
    see that function's own docstring for the false-positive class doing so
    per-side manufactured (a header-derived OLD stripped to L0 compared
    against a DWARF-derived NEW kept at L1, or vice versa, reads every real
    structural fact as an addition/removal purely from which side happened
    to carry richer evidence, not from any real change between them).
    :func:`project_snapshot_to_depth` — used standalone, e.g. by ``dump
    --depth`` or a single-snapshot caller with no comparison partner — still
    defaults to the per-snapshot answer, which is the only question that
    makes sense with no other side to agree with.

    **Why a caller ever passes *dwarf_struct_scope*/*dwarf_enum_scope*
    explicitly:** when *dwarf_sourced* is ``False``, this function clears
    *snap*'s own model ``types``/``enums`` to ``[]`` but, by this module's
    own documented scope, never touches *snap*'s raw ``snap.dwarf.structs``/
    ``.enums`` — those stay "deliberately out of scope" so
    ``diff_platform._diff_dwarf`` can keep reading them directly. That
    detector derives its own struct/enum name scope from
    ``old.types``/``new.types`` and falls back to comparing **every** raw
    DWARF struct/enum, unscoped, whenever that derived scope comes up empty
    ("If the header model is absent... fall back to comparing all DWARF
    types", that function's own comment) — a real fallback for a genuinely
    header-absent snapshot, but a false trigger here: BOTH sides' model
    ``types`` are empty only because this projection just cleared them, not
    because no header model ever existed, so private/internal DWARF-only
    structs (whose layout was never part of either side's public surface)
    leaked into the layout diff and could manufacture a breaking
    ``STRUCT_SIZE_CHANGED`` under ``--depth binary`` on two mixed-evidence
    dumps of the identical, unchanged library (Codex review, PR #1200) — a
    regression :func:`project_pair_to_depth`'s own joint-floor fix
    introduced: independently-computed per-side scoping used to leave at
    least the DWARF-sourced side's ``types`` non-empty (kept wholesale, per
    the ``if dwarf_sourced:`` branch below), which alone kept
    ``allowed_structs`` non-empty and the fallback from ever triggering in a
    mixed pair; the joint floor now strips BOTH sides together, losing that
    accidental scope. When given (:func:`project_pair_to_depth` precomputes
    them, from the ORIGINAL un-stripped snapshots, via
    :func:`_public_dwarf_scope`, only in the branch that actually needs
    them), this function pre-filters *snap*'s own raw ``dwarf.structs``/
    ``.enums`` down to that joint scope instead of leaving them untouched —
    so even though ``_diff_dwarf``'s own later re-derivation still comes up
    empty and still takes its "compare everything" fallback path, the pool
    it falls back to has already been reduced to what was genuinely publicly
    known before projection, not the raw, unscoped DWARF universe. A solo
    :func:`project_snapshot_to_depth` call (no comparison partner, so no
    scope to pass) leaves ``snap.dwarf`` exactly as untouched as before —
    this only ever narrows, never widens, what a caller already saw.

    A function/variable with ``Visibility.HIDDEN`` (a real, non-exported
    header-only declaration, never a fact a binary-only view could see at
    all) is dropped from the snapshot entirely rather than promoted to
    ``ELF_ONLY`` (Codex review, PR #1020, third round). A surviving
    function/variable is *additionally* required to appear in *snap*'s own
    raw export table (:func:`_exported_symbol_names`, when one exists)
    before promotion to ``ELF_ONLY`` — a header parser's own "declared
    public, without contrary evidence" fallback (e.g. ``dumper_castxml.
    _variable_visibility``'s un-emitted customization-point-object case)
    can mark a declaration ``PUBLIC`` even though the compiler never
    actually emitted a symbol for it, and promoting that declaration to
    ``ELF_ONLY`` would manufacture a false ``*_removed_elf_only``/
    ``*_removed`` finding for a symbol no real binary-only dump would ever
    have seen (Codex review, PR #1020, fourth round). Skipped — no
    filtering beyond the ``HIDDEN`` drop above — when *snap* carries no
    platform export table at all, so a synthetic/incomplete snapshot with
    no platform block populated keeps its prior, looser behavior rather
    than being stripped to nothing.

    That filtering, and the rebuild below, apply only when *dwarf_sourced*
    is false (a header-derived side). A surviving declaration is then
    rebuilt from binary-level facts alone
    (:func:`~abicheck.policy.depth_projection_declarations.binary_level_function`),
    and every export the headers did not declare joins as an export-only
    record, since ``elf_only_mode`` promises the maps are the export table.
    A DWARF-sourced pair's declarations are binary-depth facts already (a
    hidden-but-defined function is a debug-info fact, not a header one), so
    they are left as recorded: projecting a binary-only pair is the
    identity (bug class
    ``evidence.depth_projection_diverges_from_shallow_dump``).
    """
    if dwarf_sourced is None:
        dwarf_sourced = _structural_facts_are_dwarf_confirmed(snap)

    if not dwarf_sourced:
        # A confirmed non-export -- the fact, not the conflated enum: a
        # declaration no binary-only view could ever have seen.
        functions = declared_functions_kept(snap)
        variables = [
            v for v in snap.declarations.variables if not is_export_confirmed_absent(v)
        ]
        exported = _exported_symbol_names(snap)
        if exported is not None:
            keep = exported_or_pure_claimed(snap, exported)
            functions = [f for f in functions if f.mangled in keep]
            variables = [v for v in variables if v.mangled in exported]
        # Rebuilt from binary-level facts only, the way a binary-only dump
        # synthesizes an export with no debug subprogram: discarding header
        # evidence does not disprove it, so the header surface facts read
        # unknown (model/surface_facts.py), and no header attribute (static,
        # cv/ref qualifier, virtuality, access, deprecation, ...) reaches a
        # detector (bug class
        # `evidence.depth_projection_diverges_from_shallow_dump`).
        # `elf_only_mode` (set below) promises the maps are the export
        # table, so the exports no header declared join them too.
        extra_functions, extra_variables = export_only_declarations(
            snap, {f.mangled for f in functions} | {v.mangled for v in variables}
        )
        functions_b, variables_b = binary_level_declarations(snap, functions, variables)
        snap.declarations.functions = [*functions_b, *extra_functions]
        snap.declarations.variables = [*variables_b, *extra_variables]
    # A DWARF-sourced pair's declarations are already binary-depth facts --
    # a debug subprogram's signature, a hidden-but-defined function's
    # visibility -- so they stay as the binary-only dump recorded them:
    # projecting a binary-only dump to `binary` is the identity.

    # Preserve canonical occurrences with DWARF declarations. Rebuilding
    # typedefs through the legacy adapter can change which field findings
    # fold into a typedef retarget even when the DWARF evidence is unchanged.
    if dwarf_sourced:
        for t in snap.declarations.types:
            t.origin = ScopeOrigin.UNKNOWN
        for e in snap.declarations.enums:
            e.origin = ScopeOrigin.UNKNOWN
    else:
        snap.semantic_ir = None
        snap.declarations.types = []
        snap.declarations.enums = []
        snap.declarations.typedefs = {}
        # Sidecars keyed exactly like `typedefs` (model/snapshot.py's own
        # `typedefs_qualified`/`typedef_entity_ids` docstring) -- clearing
        # only `typedefs` left them standing, so a projected, non-DWARF-
        # sourced snapshot's typedef *identity* facts survived on one side
        # of a comparison the sibling entries above were specifically
        # stripped to make symmetric, manufacturing a residual
        # TYPEDEF_REMOVED/TYPEDEF_ADDED finding `diff_types._diff_typedefs`
        # derives from these two dicts independently of `typedefs` itself
        # (found via project_pair_to_depth's own joint-floor fix, which made
        # the params/return_type asymmetry these two sidecars had been
        # masking finally visible).
        snap.declarations.typedefs_qualified = {}
        snap.declarations.typedef_entity_ids = {}

        # See this function's own docstring ("Why a caller ever passes
        # *dwarf_struct_scope*/*dwarf_enum_scope* explicitly"): pre-scope
        # the raw DWARF layout pool to what was genuinely publicly known
        # before `types`/`enums` above were just cleared, so
        # `diff_platform._diff_dwarf`'s own later fallback-to-everything
        # (triggered because its own scope derivation now sees empty
        # `types`/`enums` on both sides) falls back to a pool that was
        # already reduced, not the raw, unscoped DWARF universe.
        from ..compare.debug_layout_view import restrict_debug_layout
        from .depth_projection_declarations import binary_purity_layout

        restrict_debug_layout(snap, dwarf_struct_scope, dwarf_enum_scope)
        # Rebuild layout-only records/enums from the (scoped) debug layout:
        # a binary-only dump of the same library carries its debug-info
        # records in `types`/`enums`, so its type detectors (type_size_changed,
        # type_field_added_compatible, ...) judge a layout change. Leaving
        # them empty sent the projected pair to the raw-layout fallback
        # instead, which spells the same change struct_size_changed/
        # struct_field_removed -- a different finding set from dumping at
        # the requested depth (bug class
        # `evidence.depth_projection_diverges_from_shallow_dump`). These are
        # debug-info facts, not the discarded header spellings.
        snap.declarations.types, snap.declarations.enums = binary_purity_layout(snap)

    snap.declarations.constants = {}
    # Sidecar keyed exactly like `constants` (same docstring as above) --
    # cleared unconditionally alongside it, not gated on `dwarf_sourced`,
    # matching `constants`' own unconditional clear two lines up.
    snap.declarations.constant_entity_ids = {}
    snap.from_headers = False
    snap.python_api = None
    # `_attach_header_graph`'s own docstring: "the header-only (L2) semantic graph" -- an L2 fact like the others above,
    # not the L4/L5 `build_source.source_graph` this function leaves untouched.
    snap.surface_graph = None
    # Header-scan facts (concept scan, export-table fallback) describe the
    # headers this projection excludes, so no gap they name applies below it.
    snap.class_template_min_args = None
    snap.module_reexports = None
    snap.cxx_concept_header_scan = None
    snap.scope_fallback = None
    snap.cxx_concept_constraints = snap.cxx_template_defaults = snap.std_reexports = (
        None
    )
    # ADR-050 `ExtractionContract`: both fingerprints are computed from
    # header-scope/compile-context inputs this function just discarded.
    # Left alone, `checker.compare()`'s `check_contracts_comparable()` can
    # still raise `ScopeMismatchError`/`ProfileMismatchError` from the two
    # sides' *original* header scopes even though the comparison this
    # snapshot now feeds is explicitly binary-only and was never going to
    # look at either scope (Codex review, PR #1020, third round).
    snap.contract = None

    if not dwarf_sourced:
        snap.elf_only_mode = True


#: Layer values :func:`_project_build_source_pack` clears between ``build``
#: and ``source`` — shared so the payload fields and their manifest coverage
#: rows can never independently drift.
_L4_L5_LAYER_VALUES = frozenset(
    {DataLayer.L4_SOURCE_ABI.value, DataLayer.L5_SOURCE_GRAPH.value}
)

#: Evidence-ladder rank per layer value, derived from ``DataLayer``'s own
#: declaration order (mirroring ``evidence_depth.DEPTH_RANK``'s identical
#: derive-don't-restate pattern) so :func:`_mark_layers_not_collected` can
#: append missing rows in a fixed, PYTHONHASHSEED-independent order instead
#: of a bare ``frozenset`` iteration's hash-dependent one (Codex review, PR
#: #1216, fifth round: two runs of an otherwise-identical projection over a
#: coverage-free pack could append the new L4/L5 rows in reversed order,
#: making the human coverage table and serialized ``layer_coverage`` array
#: non-reproducible for identical inputs).
_LAYER_RANK = {layer.value: rank for rank, layer in enumerate(DataLayer)}


def _mark_layers_not_collected(
    pack: BuildSourcePack, layer_values: frozenset[str]
) -> None:
    """Rewrite *pack*'s own ``manifest.coverage`` rows for *layer_values*, in place.

    Clearing ``pack.source_abi``/``.source_graph`` alone leaves
    ``pack.manifest.coverage``'s own ``LayerCoverage`` rows still claiming
    ``PRESENT``/``PARTIAL`` for a layer this projection just removed —
    ``evidence_report.optional_coverage()`` returns those rows directly, so
    human output, JSON ``layer_coverage``, and the D9 evidence metrics could
    still claim source-ABI/source-graph evidence backed this comparison even
    though the depth ceiling excluded it from actually being diffed (Codex
    review, PR #1020, fourth round). Demoting to ``NOT_COLLECTED`` (dropping
    every other field — ``detail``/``confidence``/counts) matches the exact
    "nothing collected" row shape every existing producer already
    constructs for a layer it never ran (e.g. ``inline.py``'s own
    ``else: LayerCoverage(layer=..., status=CoverageStatus.NOT_COLLECTED)``
    branches), so a reader can't distinguish "genuinely never collected"
    from "collected, then projected away below the requested depth" — which
    is exactly the honest claim at this depth.

    Inserts a fresh ``NOT_COLLECTED`` row for a layer in *layer_values* that
    had **no** row at all (e.g. a hand-built/typed-API-constructed pack that
    carries a payload but never tracked coverage), not just rewriting rows
    that already exist -- a projection that silently no-ops for a
    coverage-free pack would leave ``coverage_for(layer)`` reading ``None``
    exactly as it would for a pack that genuinely never attempted this
    layer, defeating this function's own "make the two indistinguishable
    honestly" contract (Codex review, PR #1216, fourth round: a downstream
    reader relying on "a coverage row exists at all" to detect a deliberate
    depth exclusion needs this guarantee to hold unconditionally).
    """
    present = {row.layer for row in pack.manifest.coverage}
    missing = sorted(
        (layer for layer in layer_values if layer not in present),
        key=lambda layer: _LAYER_RANK.get(layer, len(_LAYER_RANK)),
    )
    pack.manifest.coverage = [
        LayerCoverage(layer=row.layer, status=CoverageStatus.NOT_COLLECTED)
        if row.layer in layer_values
        else row
        for row in pack.manifest.coverage
    ] + [
        LayerCoverage(layer=layer, status=CoverageStatus.NOT_COLLECTED)
        for layer in missing
    ]


def _project_build_source_pack(
    pack: BuildSourcePack, rank: int, build_rank: int, source_rank: int
) -> BuildSourcePack | None:
    """Degrade one already-resolved ``BuildSourcePack`` to *rank*, in place.

    Called by :func:`project_snapshot_to_depth` for a snapshot's
    ``build_source`` -- an out-of-band ``--build-info``/``--sources`` pack
    included, since the CLI attaches it onto the snapshot first. Below ``build``, the whole pack carries no
    evidence an explicit ``--depth`` asked for and is dropped entirely — its
    ``manifest.coverage`` goes with it, so no separate row-demotion is
    needed there. Between ``build`` and ``source``, the L3 ``build_evidence``
    payload survives but the L4 source-ABI replay and L5 source-graph
    payloads are cleared, and their own coverage rows demoted alongside them
    (:func:`_mark_layers_not_collected`); at or above ``source``, *pack* is
    returned unchanged.
    """
    if rank < build_rank:
        return None
    if rank < source_rank:
        pack.source_abi = None
        pack.source_graph = None
        _mark_layers_not_collected(pack, _L4_L5_LAYER_VALUES)
    return pack


def project_snapshot_to_depth(
    snap: AbiSnapshot,
    depth: str | None,
    *,
    dwarf_sourced: bool | None = None,
    dwarf_struct_scope: frozenset[str] | None = None,
    dwarf_enum_scope: frozenset[str] | None = None,
) -> AbiSnapshot:
    """Return a copy of *snap* capped to what an explicit ``--depth`` requested.

    A no-op (returns *snap* itself, not a copy) when *depth* is ``None`` —
    matching ``enforce_requested_depth``'s identical "no explicit depth, no
    enforcement" contract — or when *depth* is not a recognized public rung
    (``evidence_depth.DEPTH_RANK`` doesn't know it; validation elsewhere is
    what rejects that case, this function simply declines to guess).

    Callers should apply this only to the *view* a comparison classifies
    from, after :func:`~abicheck.workflows.artifact.execute.
    enforce_requested_depth` has already confirmed the resolved evidence
    meets *depth* as a floor — this function only ever removes evidence, it
    never restores what was never resolved. It never mutates its argument,
    so a caller that also persists or reuses the original, un-projected
    snapshot (a ``dump`` artifact meant for a later, deeper comparison) is
    unaffected.

    **How much of *snap* the returned copy owns, and why it is not always
    everything.** The returned object is always a distinct ``AbiSnapshot``,
    so every field this function *rebinds* (``build_mode``, ``build_source``)
    is rebound on the copy and never on *snap* — and so is a field a caller
    rebinds afterwards. What it owns *beneath* those fields is scoped to
    what each rung actually writes to:

    * **Below ``headers``** — :func:`_strip_header_and_above_evidence`
      rewrites declarations, identity sidecars and fact bridges **in place**,
      so this rung deep-copies the whole snapshot exactly as it always has.
      That contract is unchanged.
    * **At or above ``headers``** — nothing beneath the two rebound fields is
      read-modified-written at all, so the copy is shallow and the L2 surface
      (``functions``/``types``/``enums``/``semantic_ir``/``surface_graph``/…)
      is **shared with *snap***, not duplicated. A surviving
      ``build_source`` pack is still deep-copied, because
      :func:`_project_build_source_pack` degrades one in place; below
      ``build`` the pack is dropped wholesale and needs no copy.

    So the guarantee is "projecting never mutates *snap*", which is what
    every in-tree caller depends on — **not** "the result is an independent
    mutable copy you may write through". A future caller that wants to
    mutate a projected snapshot's declarations in place must copy them
    itself; ``tests/test_depth_projection_ownership.py`` pins both halves
    (the sharing at/above ``headers``, the full ownership below it) so the
    distinction cannot quietly regress in either direction.

    This is a memory decision with a measured cause, not a micro-optimization:
    at ``--depth headers`` the old unconditional ``copy.deepcopy`` duplicated
    an entire L2 surface in order to rebind two fields — measured on a real
    327-type/4,802-function header snapshot at +34% resident (0.516 → 0.691
    GiB) and +12.5 s per comparison, paid once per member of a release
    fan-out, concurrently.

    *dwarf_sourced*, when given, overrides :func:`_structural_facts_are_dwarf_
    confirmed`'s own per-snapshot answer for *snap* alone — see
    :func:`project_pair_to_depth`'s docstring for why a comparison needs a
    JOINT answer instead. ``None`` (the default) keeps this function's own
    long-standing single-snapshot behavior, correct for a caller with no
    comparison partner to agree with.

    *dwarf_struct_scope*/*dwarf_enum_scope*, when given, pre-scope *snap*'s
    own raw ``dwarf.structs``/``.enums`` before ``types``/``enums`` are
    cleared — see :func:`_strip_header_and_above_evidence`'s own docstring
    for why :func:`project_pair_to_depth` passes these explicitly and a solo
    caller (no comparison partner, so no joint scope to compute) never does.
    """
    if depth is None:
        return snap
    depth = depth.lower()
    if depth not in DEPTH_RANK:
        return snap
    rank = DEPTH_RANK[depth]
    headers_rank = DEPTH_RANK["headers"]
    build_rank = DEPTH_RANK["build"]
    source_rank = DEPTH_RANK["source"]

    # Copy exactly what this rung writes to, not the whole object graph (the
    # docstring's "How much of *snap* the returned copy owns": a full copy of
    # a real L2 snapshot at `--depth headers` was ~100 MB to rebind two fields).
    deep = rank < headers_rank
    out = copy.deepcopy(snap) if deep else copy.copy(snap)
    if deep:
        from .depth_projection_gaps import binary_projection_gaps

        out.projection_evidence_gaps = binary_projection_gaps(
            snap,
            _structural_facts_are_dwarf_confirmed(snap)
            if dwarf_sourced is None
            else dwarf_sourced,
        )
        _strip_header_and_above_evidence(
            out,
            dwarf_sourced=dwarf_sourced,
            dwarf_struct_scope=dwarf_struct_scope,
            dwarf_enum_scope=dwarf_enum_scope,
        )
        out.invalidate_indexes()  # a prior compare's indexes list stripped entries
    if rank < build_rank:
        out.build_mode = None
    pack = out.build_source
    if pack is not None:
        # `_project_build_source_pack` degrades a surviving pack IN PLACE, so
        # a pack that survives this rung must be owned. Below `build` it is
        # dropped wholesale (returned `None`, nothing mutated), which is the
        # one case needing no copy at all -- and the case `--depth headers`
        # takes.
        if not deep and rank >= build_rank:
            pack = copy.deepcopy(pack)
        out.build_source = _project_build_source_pack(
            pack, rank, build_rank, source_rank
        )
    if rank < source_rank and out.build_source is None:
        # ADR-063 Phase 10: with no pack, the header graph on `surface_graph`
        # is the snapshot's L5 evidence (`evidence_depth.
        # resolve_l5_source_graph`), so a projection that excludes L5 must
        # drop it -- exactly what `_project_build_source_pack` does to a
        # pack's own `source_graph`. A pack that survives (a `build`-depth
        # projection) keeps it: that pack's explicit L5 "not collected" row
        # already stops the fallback. Checked after the pack is projected,
        # since below `build` the pack itself is dropped.
        # The graph's L2 declaration nodes are not L5 evidence, though: keep
        # their ids (no edges) as the runtime-only `header_declaration_ids`,
        # so a header-depth detector that asks "is this template still
        # declared" (`compare/template_instance_absence.py`) keeps its input.
        if not deep:  # below `headers` the declarations are gone too
            out.header_declaration_ids = header_declaration_ids(out)
        out.surface_graph = None
    # Record what this rung emptied, so a detector whose declared required
    # input (`compare/detector_inputs.py`) is gone reports "disabled" rather
    # than running on emptied input (bug class
    # `evidence.depth_projection_drops_lower_layer_detector_input`).
    gone = cleared_facts(snap, out, depth)
    if gone:
        out.projection_unavailable = (depth, gone)
    return out


def project_pair_to_depth(
    old: AbiSnapshot, new: AbiSnapshot, depth: str | None
) -> tuple[AbiSnapshot, AbiSnapshot]:
    """:func:`project_snapshot_to_depth` applied to both sides of a comparison,
    under one JOINT structural-evidence floor rather than two independent ones.

    Calling :func:`project_snapshot_to_depth` on each side separately (this
    function's own original shape) let ``_strip_header_and_above_evidence``
    pick :func:`_structural_facts_are_dwarf_confirmed` **per side** — so a
    header-derived OLD (stripped to L0: ``params=[]``, ``return_type="?"``,
    no ``types``/``enums``) compared against a DWARF-derived NEW of the
    IDENTICAL, unchanged library (kept at L1: real params, real return type,
    real types) read every one of NEW's real structural facts as a
    fabricated addition — worse than not projecting at all, since an
    unprojected comparison of the same two snapshots has no such asymmetry
    to manufacture. Self-comparisons (old vs. old, new vs. new) stayed clean
    because there was no asymmetry to trigger; only MIXING the two evidence
    families did.

    The fix is symmetry, not a smarter per-side heuristic: both sides fall
    to L0 together unless BOTH independently qualify as DWARF/symbols-only
    (never header-derived) — the lower of the two sides' achievable rungs,
    applied to both, so a comparison can never read one side's richer
    evidence as a change the other side never happened to reach.

    The joint answer is computed only when it can actually matter — *depth*
    recognized and below the ``headers`` rung, the one case
    :func:`_strip_header_and_above_evidence` ever runs for — mirroring
    :func:`project_snapshot_to_depth`'s own no-op contract for ``None``/an
    unrecognized rung exactly, so a caller with ``depth=None`` (the
    overwhelmingly common case: no explicit ``--depth`` given) never pays
    for, or risks failing on, a `.dwarf`/`.from_headers` read this call
    would otherwise never need at all.

    When the joint answer comes out ``False`` (at least one side is
    header-derived), this also precomputes the joint public struct/enum name
    scope (:func:`_public_dwarf_scope`, from the ORIGINAL, un-stripped
    *old*/*new*) and passes it to both sides' own projection — see
    :func:`_strip_header_and_above_evidence`'s own docstring ("Why a caller
    ever passes *dwarf_struct_scope*/*dwarf_enum_scope* explicitly") for the
    regression this closes: the joint floor above, by stripping BOTH sides'
    model ``types``/``enums`` together, removes the one thing that used to
    keep ``diff_platform._diff_dwarf``'s own scope derivation from coming up
    empty and falling back to comparing every raw DWARF struct/enum
    unscoped.
    """
    dwarf_sourced: bool | None = None
    dwarf_struct_scope: frozenset[str] | None = None
    dwarf_enum_scope: frozenset[str] | None = None
    if depth is not None:
        lowered = depth.lower()
        if lowered in DEPTH_RANK and DEPTH_RANK[lowered] < DEPTH_RANK["headers"]:
            dwarf_sourced = _structural_facts_are_dwarf_confirmed(
                old
            ) and _structural_facts_are_dwarf_confirmed(new)
            if not dwarf_sourced:
                dwarf_struct_scope, dwarf_enum_scope = pair_layout_scope(
                    *_public_dwarf_scope(old, new), old, new
                )
    return (
        project_snapshot_to_depth(
            old,
            depth,
            dwarf_sourced=dwarf_sourced,
            dwarf_struct_scope=dwarf_struct_scope,
            dwarf_enum_scope=dwarf_enum_scope,
        ),
        project_snapshot_to_depth(
            new,
            depth,
            dwarf_sourced=dwarf_sourced,
            dwarf_struct_scope=dwarf_struct_scope,
            dwarf_enum_scope=dwarf_enum_scope,
        ),
    )


def header_scope_excluded_by_depth(
    before: tuple[AbiSnapshot | None, AbiSnapshot],
    after: tuple[AbiSnapshot | None, AbiSnapshot],
    depth: str | None,
) -> bool:
    """Whether the explicitly requested *depth* is what made public-header
    scoping impossible for this pair.

    True only when *depth* ranks below ``headers``, every present side ends in
    ``elf_only_mode`` (which no public surface resolves from) and the
    projection put at least one there (the other may never have had headers). Header scoping is then outside the requested
    scope rather than a scope that failed to resolve, so a caller should not
    request it -- the same treatment a pure binary-only comparison gets.
    """
    if depth is None or DEPTH_RANK.get(depth.lower(), 99) >= DEPTH_RANK["headers"]:
        return False
    pairs = [(b, a) for b, a in zip(before, after, strict=True) if b is not None]
    return all(a is not None and a.elf_only_mode for _, a in pairs) and any(
        not b.elf_only_mode for b, _ in pairs
    )
