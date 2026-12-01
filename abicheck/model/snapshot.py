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

"""``AbiSnapshot`` — the complete captured ABI surface of one library build.

Every extraction layer (L0 symbols through L5 source graph) writes its facts
into one of this dataclass's fields, and every comparison, policy and report
stage reads them back out. It owns the shape of a snapshot only: producing one
belongs to ``extract``, persisting one to ``storage``.
"""

from __future__ import annotations

from dataclasses import InitVar, dataclass, field
from typing import TYPE_CHECKING, Any

from .abi_fundamental import AbiFundamental
from .declaration_store import (
    NOT_GIVEN,
    Declarations,
    attach_declarations as _attach_declarations,
    guard_assignment as _guard_assignment,
    install_removed_declaration_fields,
)
from .declarations import Function, Variable
from .entities import EnumType, RecordType
from .extraction_contract import DependencyInfo, ExtractionContract
from .fact import Fact, bridge_legacy_and_fact
from .graph_facts import SurfaceGraphLike
from .lazy_graph import install_lazy_graph_field
from .section_availability import SectionAvailability
from .snapshot_index import build_snapshot_indexes
from .template_default_table import TemplateDefaults
from .vocabulary import ScopeOrigin

if TYPE_CHECKING:
    from ..buildsource.model import BuildSourceRef
    from ..buildsource.pack import BuildSourcePack
    from .build_mode_facts import BuildMode
    from .dwarf_facts import AdvancedDwarfMetadata, DwarfMetadata
    from .elf_facts import ElfMetadata
    from .extraction_scope import ExtractionScope
    from .identity import EntityId
    from .kabi_facts import KabiMetadata
    from .macho_facts import MachoMetadata
    from .pe_facts import PeMetadata
    from .python_facts import (
        NumPyCapiSurface,
        PythonApiSurface,
        PythonExtMetadata,
    )
    from .semantic_ir import SemanticIR
    from .sycl_facts import SyclMetadata


def _empty_ir() -> SemanticIR:
    from .semantic_ir import SemanticIR

    return SemanticIR(canonical=False)


@dataclass
class AbiSnapshot:
    """Complete ABI snapshot of one version of a library."""

    library: str  # e.g. "libfoo.so.1"
    version: str  # e.g. "1.2.3"
    # Builder inputs, not attributes (ADR-063 Phase 10): each fills this
    # snapshot's ``semantic_ir.declarations`` store -- read declarations
    # through ``snapshot.declarations`` (``model/declaration_store.py``).
    functions: InitVar[list[Function] | None] = None
    variables: InitVar[list[Variable] | None] = None
    types: InitVar[list[RecordType] | None] = None
    elf: ElfMetadata | None = field(
        default=None
    )  # ELF dynamic/symbol metadata (Sprint 2)
    pe: PeMetadata | None = field(default=None)  # PE/COFF metadata (Windows DLL)
    macho: MachoMetadata | None = field(default=None)  # Mach-O metadata (macOS dylib)
    # Debug-layout builder inputs (ADR-063 criterion 4): any debug carrier's
    # layout payload (DWARF, or BTF/CTF/PDB reduced to it) fills the IR store's
    # backend-neutral ``declarations.debug_layout``/``debug_advanced``.
    # ``NOT_GIVEN`` (not ``None``) by default: an explicit ``None`` means "no
    # debug info" and must clear, not fall back to a given IR's store.
    dwarf: InitVar[DwarfMetadata | None] = NOT_GIVEN
    dwarf_advanced: InitVar[AdvancedDwarfMetadata | None] = NOT_GIVEN
    sycl: SyclMetadata | None = field(
        default=None
    )  # SYCL PI plugin metadata (ADR-020b)
    python_ext: PythonExtMetadata | None = field(
        default=None
    )  # CPython extension-module facts: init export, abi3/Limited-API status,
    # and imported CPython C-API symbols (G14). None for non-extension libraries.
    kabi: KabiMetadata | None = field(
        default=None, kw_only=True
    )  # Linux kernel Module.symvers metadata (G23-D1). Keyword-only so inserting
    # it among the optional metadata fields cannot shift any positional argument.
    python_api: PythonApiSurface | None = field(
        default=None, kw_only=True
    )  # Python-visible API surface (functions/classes/methods/signatures)
    # recovered from a `.pyi` type stub (G23). Keyword-only (like ``kabi``) so
    # inserting it among the optional metadata fields cannot shift the positional
    # slot of ``enums``/``typedefs``/… for callers that build snapshots
    # positionally. None when no stub was found — the C-ABI/export view can't see
    # this surface, so it's a separate check.
    numpy_capi: NumPyCapiSurface | None = field(
        default=None, kw_only=True
    )  # NumPy C-API consumption (_ARRAY_API/_UFUNC_API, NPY_TARGET_VERSION)
    # recovered from binary evidence (G26). Keyword-only for the same reason
    # as ``kabi``/``python_api``. None when the binary could not be scanned
    # or predates this field; an ordinary, successfully-scanned non-NumPy
    # library carries a real surface with both flags False (CodeRabbit review).
    enums: InitVar[list[EnumType] | None] = None  # builder inputs, as above
    typedefs: InitVar[dict[str, str] | None] = None
    constants: InitVar[dict[str, str] | None] = None
    elf_only_mode: bool = False  # True when dumped without headers (all functions are ELF_ONLY provenance)
    from_headers: bool = False  # True when the ABI surface was parsed from public headers (castxml/AST), as opposed to DWARF debug info or the symbol table. Drives the HEADER_AWARE evidence tier — DWARF-derived declarations populate the same functions/types lists but must NOT be mistaken for header-level evidence.
    # Which L2 header-AST backend produced this snapshot ("castxml" | "clang" |
    # "hybrid"), set only when from_headers is True. Some facts were captured
    # by only one backend originally (deprecated/EnumType.is_scoped/
    # TypeField.default/RecordType.is_abstract/Function.is_override —
    # castxml-only; see dumper_clang.py — G31 Phase C's backend audit closed
    # that gap for all five, across two passes);
    # TypeField.default and Param.default (both now cross-producer but NOT
    # cross-comparable — castxml keeps the verbatim source expression, clang
    # a literal/structural fingerprint) still need detectors to gate on BOTH
    # sides sharing the SAME producer, not merely on from_headers, or a
    # producer mismatch reads as every such fact being silently removed
    # (Codex review, PR #582; fact_provenance.py's
    # same_producer_backed_fact_qualified/fact_producer vs.
    # both_known_backed_fact is the two variants of that gate — the latter
    # for a directly cross-comparable fact like deprecated/is_scoped). None
    # for non-header snapshots (DWARF/symbols-only) and for snapshots
    # predating this field.
    #
    # "hybrid" (G28 Phase 3, ``--ast-frontend hybrid``, ``dumper_hybrid.
    # merge_snapshots()``) means this snapshot was built by running BOTH
    # castxml and clang over the same headers and merging them field-by-field
    # — see ``fact_provenance`` below for which specific facts were actually
    # castxml-sourced on this merged snapshot, since a whole-snapshot producer
    # tag alone can't tell a caller that.
    # Keyword-only (Codex review, PR #582): positional fields follow, so a
    # positional caller would bind "elf" here instead of to platform.
    ast_producer: str | None = field(default=None, kw_only=True)

    # Resolved L2 executable/compiler identity used to create the header AST.
    # Kept as string metadata so older readers can ignore it and newer tools can
    # add fields without another model migration.  Empty on snapshots predating
    # schema v11 and on binary/debug-only snapshots.
    ast_toolchain: dict[str, str] = field(default_factory=dict, kw_only=True)
    # Set only when the user explicitly opted into an auto CastXML→Clang
    # fallback.  The reason remains visible after snapshot serialization.
    ast_fallback_reason: str | None = field(default=None, kw_only=True)
    # ADR-085 D3: castxml cannot record a class-template pattern's parameter
    # defaults, so a castxml run scans the public headers it parsed for a
    # template parameter list with a default argument. True: one exists, so
    # the defaults are not recorded and a default-argument change is not
    # assessed. False: the scan found none. A clang run records class- and
    # function-template defaults itself and scans only for an alias or variable
    # template with a default, the two families it does not model (extractor
    # generation 18). None: no scan ran (any other producer, a clang snapshot
    # before generation 18, and every snapshot predating schema v63).
    template_default_header_scan: bool | None = field(default=None, kw_only=True)
    # Neither header backend models a C++20 concept or a requires-clause, so a
    # castxml or clang run scans its public headers for one
    # (extract/headers/concept_scan.py, extractor generation 41). True: one is
    # declared and its constraints were not observed. False: the scan found
    # none. None: no scan ran (another producer, or an older dump). Persisted
    # as the ``abicheck.cxx_concept_header_scan`` extension fact of the debug
    # section (storage/extension_fact_catalog.py), not as a section key.
    cxx_concept_header_scan: bool | None = field(default=None, kw_only=True)
    # The public headers' C++20 concepts and template constraints, modelled by the clang header backend (extract/headers/clang/concept_constraints.py,
    # encoding in model/concept_constraint.py). None: not modelled (castxml, a C parse, no declared public set, an older dump).
    # Persisted as the ``abicheck.cxx_concept_constraints`` extension fact of the debug section.
    cxx_concept_constraints: dict[str, str] | None = field(default=None, kw_only=True)
    # Public template facts from the header AST. None means the table was not collected.
    class_template_min_args: dict[str, int] | None = field(default=None, kw_only=True)
    cxx_template_defaults: dict[str, TemplateDefaults] | None = field(
        default=None, kw_only=True
    )
    cu_stack_protector: dict[str, int] | None = field(default=None, kw_only=True)
    binary_purity: dict[str, Any] | None = field(default=None, kw_only=True)
    # ADR-015 origin of each typedef key (bare and qualified), classified by apply_provenance from the producer's declaring
    # header; a key absent (or None: never classified, DWARF, an older dump) is UNKNOWN, never private.
    # Extension fact ``abicheck.typedef_origins`` of the declarations section.
    typedef_origins: dict[str, ScopeOrigin] | None = field(default=None, kw_only=True)
    # Public headers' ``using std::X;`` re-exports, declared name -> std:: target
    # ({}: none; None: not modelled). Extension fact ``abicheck.std_reexports``.
    std_reexports: dict[str, str] | None = field(default=None, kw_only=True)
    # SHA-256 of the binary's bytes this snapshot was dumped from (ADR-090 D1(c)
    # identity; extension fact ``abicheck.binary_sha256``). None: not recorded.
    binary_sha256: str | None = field(default=None, kw_only=True)

    # CastXML version-gate outcome (schema v13, ``castxml_policy.py``). None on
    # snapshots not produced by a version-gated CastXML L2 scan (older
    # snapshots, clang/DWARF/symbols-only snapshots). False means the scan ran
    # against an out-of-policy CastXML build ONLY because the caller passed the
    # explicit ``--allow-unsupported-castxml`` override — by default an
    # unsupported version aborts the scan before headers are parsed, so no
    # snapshot with ``ast_toolchain_supported=False`` should exist unless that
    # override was used. A caller must treat such a snapshot as not eligible
    # to become a new strict baseline without a further explicit acknowledgment.
    ast_toolchain_supported: bool | None = field(default=None, kw_only=True)
    ast_toolchain_unsupported_reasons: list[str] = field(
        default_factory=list, kw_only=True
    )

    # Resolved SYCL/DPC++ host-vs-device AST context (ADR-050 D5, G32 Phase
    # D) -- "host"/"device" when the L2 header AST was produced by a
    # DPC++-capable compiler (abicheck.sycl_context's selector), None for an
    # ordinary clang/castxml dump, which has no host/device "kind" concept
    # at all. Read by dumper_contract._attach_extraction_contract the same
    # way it already reads ast_toolchain, and folded into
    # compute_extraction_contract's profile_fingerprint only when non-None
    # (never for an ordinary dump, to keep every pre-Phase-D fingerprint
    # byte-for-byte unchanged).
    frontend_context_kind: str | None = field(default=None, kw_only=True)

    # Structured compile-context provenance (schema v15, P1 toolchain-profile
    # audit). None/() on a pre-v15 snapshot and on any snapshot not built from
    # a header-AST parse (DWARF/symbols-only, PE/Mach-O without headers) — the
    # same conservative "unknown, don't guess" default every other tri-state
    # provenance field here uses.
    #
    # The resolved C/C++ standard actually used for the header parse: an
    # explicit -std=/--std=/std: value verbatim, or "gnu++20" when the
    # requires/concept heuristic forced it (dumper.py's force_cpp20 path) —
    # never a guess at the frontend's own unpinned default.
    ast_resolved_standard: str | None = field(default=None, kw_only=True)
    # The __cplusplus literal mandated by ast_resolved_standard (e.g.
    # "201703L" for "gnu++17"), looked up from a static ISO-standard table —
    # None when ast_resolved_standard is unset or not a recognized C++ edition.
    ast_cplusplus_macro: str | None = field(default=None, kw_only=True)
    # The ordered extra compiler arguments passed to the header frontend
    # (--compiler-option tokens, then a shlex-split composed-flags string) — the exact
    # argv tail, for reproducibility and fingerprinting.
    ast_compile_args: tuple[str, ...] = field(default_factory=tuple, kw_only=True)
    # The --sysroot passed to the header frontend, if any.
    ast_sysroot: str | None = field(default=None, kw_only=True)

    # DWARF-vs-header-AST layout-backfill coherence (schema v16, P0 evidence-
    # coherence audit). Populated only on the clang-L2-backend + DWARF-present
    # path where dumper_layout_backfill.backfill_dwarf_layout() actually runs
    # (None/() everywhere else — castxml already computes its own layout, so
    # there is nothing to reconcile against DWARF at all, and this is *not*
    # the same as "unavailable": a castxml snapshot's layout is trivially
    # self-consistent by construction). One of:
    #   "matched"     — every header record eligible for backfill found a
    #                    corroborated DWARF counterpart (or none needed one).
    #   "partial"     — some records backfilled; others had no DWARF
    #                    candidate at all (e.g. declared but never
    #                    instantiated in this binary) or an ambiguous bare
    #                    name — benign, expected on a real binary, not a
    #                    disagreement.
    #   "mismatch"    — at least one header record found a *unique* DWARF
    #                    candidate by name but the two disagreed on kind
    #                    (struct/union) or had no corroborating field/base
    #                    overlap — backfill_dwarf_layout already refuses to
    #                    merge that record's layout (it stays header-only,
    #                    incomplete), so no incorrect data reaches the
    #                    snapshot; this field exists purely so that refusal
    #                    is visible instead of silent. See
    #                    dwarf_layout_coherence_mismatches for which types.
    #   "unavailable" — the clang L2 backend ran but the binary carried no
    #                    usable DWARF at all, so backfill could not be
    #                    attempted (every header record needing layout stays
    #                    permanently layout-blind).
    dwarf_layout_coherence: str | None = field(default=None, kw_only=True)
    # Header record names backfill_dwarf_layout found a uniquely-named DWARF
    # candidate for but rejected as not corroborated (the "mismatch" reason
    # above) — empty unless dwarf_layout_coherence == "mismatch".
    dwarf_layout_coherence_mismatches: tuple[str, ...] = field(
        default_factory=tuple, kw_only=True
    )

    # v47: the `--exclude-header` patterns this snapshot was dumped under; v48:
    # the rule they matched by (`"glob"`/`"exact"`). Rules and readers:
    # `model/header_exclusion_record.py`, `extract/header_exclusions.py`.
    excluded_header_matching: str = field(default="glob", kw_only=True)
    excluded_header_patterns: tuple[str, ...] = field(
        default_factory=tuple, kw_only=True
    )
    # v52 (ADR-075): ownership rules; None = unrecorded, never "full".
    extraction_scope: ExtractionScope | None = field(default=None, kw_only=True)
    # v55 (ADR-063 2026-10-01 amendment): every identifier token the public
    # header set's raw text spells, every preprocessor branch included
    # (`extract/public_header_identifiers.py`). None = not captured or not
    # vouched for -- never "the headers spell nothing".
    public_header_identifiers: frozenset[str] | None = field(default=None, kw_only=True)
    public_header_identifiers_fact: Fact[frozenset[str] | None] | None = field(
        default=None, kw_only=True
    )

    # G28 Phase 3 — per-fact producer provenance for a "hybrid" snapshot only
    # (empty for every ordinary single-backend snapshot; ``ast_producer`` alone
    # already answers the question there). Keyed by the stable strings built by
    # ``fact_provenance.func_fact_key``/``var_fact_key``/``type_fact_key``/
    # ``enum_fact_key``/``field_fact_key``, valued "castxml" or "clang" — which
    # backend's value ``dumper_hybrid.merge_snapshots()`` actually used for
    # that one fact on that one declaration. A key absent from this dict (on a
    # hybrid snapshot) means neither backend populated it — same "unknown,
    # don't manufacture a finding" convention as every other tri-state field
    # here. See ``abicheck/fact_provenance.py`` for the reader-side helpers
    # every ``_both_castxml_backed``-gated detector uses instead of trusting
    # ``ast_producer`` alone once a hybrid snapshot is in play.
    fact_provenance: dict[str, str] = field(default_factory=dict, kw_only=True)

    # ADR-063 Phase 0/10: the fact families whose persisted values this
    # snapshot's own writer could not vouch for -- decided once, at load
    # time, from the document's schema version and producer
    # (``storage/snapshot_reliability_flags.py``). Empty for every fresh dump.
    # Replaces the eight former ``*_facts_reliable`` booleans; read it only
    # through ``model.snapshot_reliability.family_reliable`` (the per-family
    # rationale lives there). Persisted as those eight historical keys, in
    # their historical position, so the wire format is unchanged.
    stale_fact_families: frozenset[str] = field(default=frozenset(), kw_only=True)

    # Phase 3: binary format platform — detected from ELF/PE/MachO metadata.
    # None = unknown / not yet detected.
    # Populated by detect_platform() in pipeline or by the dumper.
    platform: str | None = None  # "elf" | "pe" | "macho" | None

    # Phase 4: language profile — detected from symbol mangling / extern "C" annotations.
    # None = unknown / mixed / not yet detected.
    # Populated by detect_profile() in pipeline or by the dumper.
    language_profile: str | None = None  # "c" | "cpp" | "sycl" | None

    # ADR-024 §D5.3 — structured confidence signal for header-scope resolution.
    # Set by the dumper when public-header scoping was *requested* but could not
    # be applied as intended, so the surface had to fall back to the export
    # table. The previously bare ``UserWarning`` (PR #259) is retained for human
    # output; this field makes the same fact machine-readable so the surface
    # ledger can disclose reduced confidence. None = scoping succeeded or was
    # never requested. Recognised values:
    #   "header-backend-unavailable" — selected header backend missing / header
    #                                  parse failed
    #   "export-binding-unresolved"  — headers parsed and KEPT (from_headers
    #                                  stays True), but no declaration could be
    #                                  bound to any export, exactly or across
    #                                  mangling schemes (extract.
    #                                  header_export_binding); the exports are
    #                                  compared from the export table only
    #   "mangling-fallback"          — legacy (stored snapshots only): headers
    #                                  parsed, nothing matched, and the header
    #                                  surface was discarded
    scope_fallback: str | None = None

    # Full-stack dependency info (populated by --follow-deps)
    dependency_info: DependencyInfo | None = field(default=None)

    # Provenance metadata (schema v4) — tracks where/when a snapshot was created
    git_commit: str | None = None  # SHA from git rev-parse HEAD at dump time
    git_tag: str | None = None  # e.g. "v2.0.0", set via --git-tag or auto-detected
    created_at: str | None = None  # ISO 8601 timestamp, auto-set at dump time
    build_id: str | None = None  # opaque CI identifier (run ID, build number, etc.)
    # Build-mode capture (schema v5) — normalized compiler / stdlib / std
    # mode. Used to attribute layout/mangling differences to build
    # configuration rather than real ABI breaks. An ELF dump records it from
    # the image's DW_AT_producer/DW_AT_language/.comment
    # (``extract.build_mode_capture``); the stdlib-ABI detectors prefer it and
    # otherwise derive the stdlib dimensions from mangled symbols at compare
    # time (``build_mode_from_signals``). See
    # ``abicheck/build_mode.py`` for the dataclass and detector logic.
    # None when nothing recorded it.
    build_mode: BuildMode | None = None
    # Optional on-disk artifact path that produced this snapshot.
    # Keyword-only (placed after all other fields) to prevent accidental positional binding.
    # Used by binary-only fallback detectors that need lightweight disassembly.
    source_path: str | None = field(default=None, kw_only=True)
    # mtime (st_mtime, seconds) of source_path at dump time. Lets a later
    # best-effort re-probe against source_path (e.g. l0_export_delta's
    # fold_l0_hard_removals) detect that the on-disk binary has since changed
    # — e.g. rebuilt in place after this snapshot was dumped to JSON — and
    # decline to trust it, keeping a pre-dumped-snapshot compare reproducible.
    # None for snapshots predating this field, or when source_path is None.
    # Honours SOURCE_DATE_EPOCH the same way created_at does (dumper._safe_mtime)
    # so two dumps of identical binary content stay byte-identical.
    source_mtime: float | None = field(default=None, kw_only=True)
    # True when source_mtime is a SOURCE_DATE_EPOCH substitution rather than
    # source_path's real filesystem mtime (dumper._safe_mtime). Persisted
    # because the *compare*-time environment may not have SOURCE_DATE_EPOCH
    # set even though the *dump* that produced this snapshot did (e.g. a CI
    # dump step under a pinned epoch, followed by an interactive compare
    # later with no such variable set) — fold_l0_hard_removals needs to know
    # the recorded value can never match a live re-probe's real mtime
    # regardless of what's in its own environment (Codex review: gating on
    # compare-time os.environ alone missed this combination). False (not
    # None) for snapshots predating this field, matching the pre-epoch-aware
    # default of trusting a real mtime.
    source_mtime_epoch: bool = field(default=False, kw_only=True)
    # st_size of source_path at dump time — a second, cheap identity signal
    # alongside source_mtime for the same fold_l0_hard_removals re-check.
    # mtime alone can't catch a content-preserving-timestamp rebuild (e.g.
    # `cp -p`, `touch -r`, a coarse-mtime filesystem); size doesn't need
    # SOURCE_DATE_EPOCH gating the way mtime does — two reproducible builds
    # of identical content have identical size by definition, so recording
    # the real size never threatens the byte-identical-dump guarantee.
    source_size: int | None = field(default=None, kw_only=True)

    # ADR-028 (schema v7) — optional reference to an out-of-band BuildSourcePack
    # carrying L3/L4/L5 source/build/graph evidence. Only a lightweight
    # reference (content hash + coverage summary) lives in the snapshot; the
    # heavyweight pack is content-addressed on disk and versions independently
    # (BUILD_SOURCE_PACK_VERSION). None when no evidence was collected. Old readers
    # ignore this optional field (ADR-015 backward-compatibility).
    build_source_pack: BuildSourceRef | None = field(default=None, kw_only=True)

    # Single-artifact UX — optional *inline* BuildSourcePack carrying the
    # normalized L3 build-info + L4/L5 source facts directly inside the
    # snapshot, so `compare old.json new.json` works with no out-of-band pack
    # directories. Populated by `dump --build-info/--sources`; serialized under
    # the "build_source" key. None when nothing was embedded. Old readers ignore
    # this optional field (ADR-015). When both are present, the embedded facts
    # are authoritative for the compare and `build_source_pack` is the matching
    # provenance reference.
    build_source: BuildSourcePack | None = field(default=None, kw_only=True)

    # ADR-063 Phase 3 (D5, schema v29) — the one evidence graph
    # `compare/surface_graph.py`'s public-surface builder and (when present)
    # the L5 builder both write into, unconditionally: unlike `build_source`
    # above, this is never gated on `--sources`/`--build-info` evidence —
    # every freshly extracted snapshot whose headers were parsed gets one.
    # `None` only for a snapshot predating this field, or one whose headers
    # were never parsed at all (a pure binary-only L0/L1 dump); a query over
    # such a snapshot goes through `policy.public_surface_index.
    # resolve_public_surface()`'s lazy, in-memory approximate backfill
    # instead — never through `PublicSurfaceQuery.resolve()` directly, and
    # never persisted back onto the loaded object. `build_source.source_graph`
    # stays a live alias to the identical object whenever both are populated.
    # A stored graph is decoded on first read (`model/lazy_graph.py`).
    surface_graph: SurfaceGraphLike | None = field(default=None, kw_only=True)

    # ADR-029 — True when this snapshot's public-header AST was parsed using the
    # real build context (a compile_commands.json supplied to `dump -p`), so the
    # declared API facts reflect the build's ABI-relevant flags. Lets the
    # build-evidence diff suppress HEADER_PARSE_CONTEXT_DRIFT when the headers
    # were in fact parsed with that context. Defaults False (older snapshots and
    # context-free dumps); ignored by old readers (additive optional field).
    parsed_with_build_context: bool = field(default=False, kw_only=True)

    # ADR-039 — the preprocessor macros the build actually defines (its active
    # ``-D`` set, harvested from the compile database). Empty means context-free
    # / unknown.
    build_context_defines: set[str] = field(default_factory=set, kw_only=True)
    # ADR-039 — registry of *conditional* record fields the header parse knows
    # about, with their full declaration: ``{type: {field: {"guard": macro,
    # "type": type_name, "is_bitfield": bool, "bitfield_bits": int|None,
    # "access": str, "is_const": bool, "is_volatile": bool, "is_mutable": bool,
    # "is_last": bool}}}`` (each field entry is a mixed-value dict, not
    # ``dict[str, str]``; a field may also carry ``"negative": True`` for an
    # ``#ifndef`` guard or ``"ambiguous": True`` when its guard macro is
    # conditionally ``#undef``/``#define``d). ``is_last`` marks a field that is
    # terminal in its record's source order — the reconciler only clears a presence
    # delta for a terminal field, so re-adding it cannot reorder a sibling. A
    # field lives here iff its presence is gated by a ``#if defined(GUARD)``
    # region, whether or not a context-free parse pruned it from the type's
    # ``fields`` list. Carrying the *declaration* (not just the guard) lets
    # ``diff_reconcile`` prove a pruned-field presence delta is a
    # context-free-parse artifact **and** that the field's declaration is
    # unchanged — so a guarded field whose type changed (a real ABI break) is
    # never cleared. Corroborating build evidence only; it never deletes a finding
    # artifact evidence proves (the authority rule, ADR-028).
    conditional_fields: dict[str, dict[str, dict[str, object]]] = field(
        default_factory=dict, kw_only=True
    )

    # ADR-050 D1 (schema v14) — profile/scope fingerprints proving this
    # snapshot's extraction contract, checked by
    # ``comparability.check_contracts_comparable`` before a compare is
    # allowed to produce a verdict. None on every snapshot predating this
    # field and on a symbols-only dump with no header-AST/public-header
    # inputs at all (see ``ExtractionContract``'s own docstring). Keyword-only
    # for the same reason as the other optional metadata fields above.
    contract: ExtractionContract | None = field(default=None, kw_only=True)

    # Dependency-scoping mode (schema v18) — whether toolchain/system-header
    # declarations were excluded from this snapshot's flat lists/DWARF
    # collections by ``dumper_scoping.scope_snapshot_excluding_dependencies``
    # ("filtered") or deliberately kept ("full", via ``--include-system-declarations``).
    # ``dump`` and ``compare``'s own live-binary dumping (``service.run_dump``)
    # both filter by default and tag "filtered"; a direct Python API caller of
    # ``service.run_dump``/``resolve_input`` gets the opposite default
    # (``include_dependencies=True``, tagging "full"), preserving every other
    # caller (``scan``, MCP, ...) that doesn't opt in explicitly.
    # ``None`` means "not recorded" — every snapshot predating this field.
    # Deliberately NOT treated as equivalent to ``"full"`` anywhere: since
    # ``dumper_scoping.py``'s filtering already shipped as the ``dump``
    # default before this field existed, an ordinary pre-v18 baseline is
    # usually already-filtered content that simply predates the tag —
    # assuming ``"full"`` for it would spuriously flag the single most
    # common workflow (compare a cached baseline against a fresh dump) as
    # not comparable. ``comparability.check_contracts_comparable`` only
    # raises ``ScopeMismatchError`` when BOTH sides carry an explicit,
    # non-``None`` value and they differ — which still catches the
    # originally-reported danger (a filtered ``dump`` baseline compared
    # against an unfiltered ``compare`` live dump, e.g. one built by a
    # direct Python API caller) once both sides come from a current abicheck
    # build, without touching the irrecoverable ambiguity of an old, untagged snapshot.
    dependency_scope: str | None = field(default=None, kw_only=True)

    # Builder inputs too (schema v25/v31 sidecars): see declaration_store.py.
    typedefs_qualified: InitVar[dict[str, str] | None] = field(
        default=None, kw_only=True
    )
    typedef_entity_ids: InitVar[dict[str, EntityId] | None] = field(
        default=None, kw_only=True
    )
    constant_entity_ids: InitVar[dict[str, EntityId] | None] = field(
        default=None, kw_only=True
    )

    # ADR-063 Phase 5: Fact[str | None] sibling of ast_resolved_standard --
    # the one remaining case-(b) field outside the four declaration
    # dataclasses. Same "None already unambiguously means not captured"
    # shape as RecordType/EnumType/Variable/Function's own case-(b) fields;
    # see __post_init__ below for the bridge. Appended at the tail per this
    # package's own field-order convention (model/AGENTS.md) -- Codex review, PR #982.
    ast_resolved_standard_fact: Fact[str | None] | None = field(
        default=None, kw_only=True
    )

    # ADR-063 Phase 6/10: the snapshot's IR -- its declaration store plus,
    # when a normalizer ran (``canonical``), the ``OccurrenceId``-keyed
    # canonical facts. Never ``None`` after construction.
    semantic_ir: SemanticIR | None = field(default=None, kw_only=True)
    # Every fact BOTH header-AST backends resolved, disagreeing, on a hybrid
    # merge — keyed by ``semantic_ir_conflict_key``, absent key == none. Not
    # ``fact_provenance``: that keeps only the winner's name, per declaration.
    semantic_ir_conflicts: dict[str, str] = field(default_factory=dict, kw_only=True)

    # Workstream F S1 (v44): True only for a binary-less header-AST dump
    # (no SO_PATH) -- no ELF/PE/Mach-O evidence, mangled names are guessed.
    header_only: bool = field(default=False, kw_only=True)

    # Runtime-only provenance qualifier (not serialized — popped in
    # snapshot_to_dict). True when ``from_headers`` was *inferred* for a legacy
    # snapshot that predates the explicit ``from_headers`` key, rather than set
    # explicitly by the dumper or loaded verbatim. Source-level detectors that
    # must only fire on genuine header evidence (e.g. parameter renames) require
    # ``from_headers and not from_headers_inferred`` so ambiguous legacy
    # DWARF-only baselines do not produce false API breaks.
    from_headers_inferred: bool = field(default=False, repr=False, compare=False)

    # Runtime-only source-read licence, granted only where the extraction really
    # *read* the paths it records; `buildsource/source_inputs.py` owns the
    # contract and the predicate, and `pattern_preprocessor_scan.
    # snapshot_source_licence` is what consumers ask. Never serialized
    # (`storage/snapshot_encode.py` drops it), so a loaded snapshot cannot
    # license itself. Keyword-only per `api.positional_slot_rebinding`.
    live_source_evidence: bool = field(
        default=False, repr=False, compare=False, kw_only=True
    )
    # Runtime-only, like `live_source_evidence`: the preprocessor the S2
    # pre-scan runs for this side, resolved from the compile context its L4
    # replay used (`workflows/artifact/embed_side.py`). `None` (a stored or
    # unembedded snapshot) means the pre-scan's own `clang++` default.
    live_preprocessor_clang_bin: str | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )
    # Runtime-only, like `live_source_evidence`: notices the *loader* raised
    # about where this snapshot came from (ADR-062 D2: a stored package
    # produced under a different extractor/resolver generation). Read into
    # `DiffResult.coverage_warnings` by `confidence.compute_confidence`; never
    # serialized (`storage/snapshot_encode.py` drops it), so a notice is
    # about this run's load, not a property a stored snapshot carries.
    load_notices: tuple[str, ...] = field(
        default=(), repr=False, compare=False, kw_only=True
    )
    # ADR-062 D2: the ``(extractor, resolver, source)`` generations of the
    # build that extracted these facts, persisted as the document's
    # ``fact_generations`` key (storage/generation_migrations.py). ``None``
    # means "extracted by this process", so the writer stamps this build's
    # generations; a loaded snapshot always carries the stated triple (0 for
    # an unstated axis), so re-saving an old baseline never re-dates it.
    fact_generations: tuple[int, int, int] | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )
    # The extractor generation whose type spellings this snapshot carries
    # when loading migrated an older document; persisted inside the
    # ``fact_generations`` stamp so a re-save is never migrated twice.
    spellings_generation: int | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )
    # The ``dump_provenance`` block the ``dump`` write path folds into the
    # document (``cli_dump_helpers.fold_dump_provenance``): how this
    # snapshot was produced -- requested/effective depth, frontend, toolchain.
    # Carried on the model so ``load_snapshot`` -> ``save_snapshot`` keeps it
    # verbatim (ADR-066: the snapshot carries this block; a re-save never
    # re-stamps it). ``None`` for a snapshot no ``dump`` produced.
    dump_provenance: dict[str, object] | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )
    # Runtime-only, like `live_source_evidence`: True when the export table
    # (`elf`) was read from a static archive's own symbol index (ADR-086),
    # not from a linked image -- so the dynamic-section facts (SONAME,
    # versioning, visibility, DT_NEEDED) were never observable. Never
    # serialized (`storage/snapshot_encode.py` drops it).
    static_archive: bool = field(default=False, repr=False, compare=False, kw_only=True)
    # Runtime-only, like `static_archive`: the ``decl://``/``type://``/
    # ``template_decl://`` node ids of the header (L2) graph, kept by
    # `policy/depth_projection.py` when a projection below ``source`` clears
    # `surface_graph` (the L5 fallback, ADR-063 Phase 10). Ids only, no edges,
    # so `evidence_depth.resolve_l5_source_graph` cannot read it as L5
    # evidence; `compare/template_instance_absence.py` reads it as the L2
    # "is this template still declared" fact. `None` when nothing was kept.
    # Never serialized (`storage/snapshot_encode.py` drops it).
    header_declaration_ids: frozenset[str] | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )
    # Runtime-only, like `header_declaration_ids`: ``(depth, facts)`` when a
    # `policy/depth_projection.py` projection cleared facts this snapshot
    # carried -- the names `compare/detector_inputs.py` declares detectors
    # read. The registry disables a detector whose required fact is listed
    # ("disabled: <fact> not available at depth X") instead of running it on
    # emptied input. Never serialized.
    projection_unavailable: tuple[str, frozenset[str]] | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )
    # Runtime-only, like `projection_unavailable`: the evidence a depth
    # projection could not reproduce from what this snapshot stored (a
    # header-built snapshot projected to `binary` has no persisted debug-info
    # subprogram/variable or record-relation facts). Read by
    # `policy/analysis_assurance/_depth_projection.py`, which lowers the run
    # to `partial` and names each item. Never serialized.
    projection_evidence_gaps: tuple[str, ...] = field(
        default=(), repr=False, compare=False, kw_only=True
    )
    # Runtime-only: ``(section kind, diagnostic)`` for each stored section
    # this build could not use (ADR-062 D14/D15: an unknown must-understand
    # extension, a newer section version, a ``failed`` or ``not_collected``
    # section). Its fields hold defaults, not evidence;
    # `compare/section_readers.py` resolves every analysis reading it to not
    # comparable. Never serialized.
    unreadable_sections: tuple[tuple[str, str], ...] = field(
        default=(), repr=False, compare=False, kw_only=True
    )
    # Runtime-only: every section that is not ``present`` on this snapshot,
    # with its status (`model/section_availability.py`, ADR-062 D15). Set
    # together with `unreadable_sections`; read by the assurance layer and
    # the report. Never serialized as itself.
    section_availability: tuple[SectionAvailability, ...] = field(
        default=(), repr=False, compare=False, kw_only=True
    )
    # Runtime-only companion of `unreadable_sections`: the stored document's
    # ADR-062 D14/D15 carriers (a `storage.wire_extensions.WireExtensions`:
    # blocked/failed/unknown sections, header and record extensions) this
    # snapshot was decoded from, written back by the next save. A field, not a
    # side table, so `dataclasses.replace`, `copy` and pickle keep it together
    # with `unreadable_sections`. Never serialized as itself.
    wire_extensions: object | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )
    # {guard macro: function names} the castxml parse could not see in a
    # preprocessor branch its configuration excluded
    # (`extract/headers/preprocessor_branches.py`); persisted since schema v67.
    # `None`: no scan ran (another producer, a multi-TU manifest, pre-v67).
    live_preprocessor_hidden: dict[str, tuple[str, ...]] | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )
    # Schema v69: each typedef's target ABI fact (model/abi_fundamental.py),
    # keyed like `typedefs_qualified`. `None`: the producer captured none. A
    # typedef with no entry has no fact (its target is not a fundamental).
    typedef_abi_facts: dict[str, Fact[AbiFundamental]] | None = field(
        default=None, repr=False, compare=False, kw_only=True
    )

    # Indexes (built lazily)
    _func_by_mangled: dict[str, Function] | None = field(
        default=None, repr=False, compare=False
    )
    _var_by_mangled: dict[str, Variable] | None = field(
        default=None, repr=False, compare=False
    )
    _type_by_name: dict[str, RecordType] | None = field(
        default=None, repr=False, compare=False
    )

    def __post_init__(self, *builder_inputs: object) -> None:
        _attach_declarations(self, builder_inputs, _empty_ir)
        self.ast_resolved_standard, self.ast_resolved_standard_fact = (
            bridge_legacy_and_fact(
                self.ast_resolved_standard, self.ast_resolved_standard_fact, None, None
            )
        )
        self.public_header_identifiers, self.public_header_identifiers_fact = (
            bridge_legacy_and_fact(
                self.public_header_identifiers,
                self.public_header_identifiers_fact,
                None,
                None,
            )
        )
        __import__("importlib").import_module(
            ".semantic_ir_legacy_adapter", __package__
        ).finalize_snapshot_semantic_ir(self)  # ADR-063 T3 + 6B, avoids a cycle

    def index(self) -> None:
        """Build lookup indexes. Uses first-wins for duplicate mangled names.

        Idempotent — a second call is a no-op. ``function_map``/
        ``variable_map``/``type_by_name`` already guard their own lazy
        ``self.index()`` call on ``is None``, but several detector modules
        (``diff_cpp_patterns.py``, ``diff_templates.py``, ``diff_filtering.py``,
        ``post_processing.py``) call ``index()`` directly, once per detector,
        without knowing whether an earlier detector already indexed this same
        snapshot. Without this guard, ``index()`` unconditionally rebuilt all
        three maps *and re-logged* every duplicate-name warning below on each
        call — for one compare/scan run with a genuine duplicate type name,
        the identical warning could log up to ~7 times per side.

        This trades away rebuild-on-mutation (Codex/CodeRabbit review):
        appending to ``functions``/``variables``/``types`` *after* an
        earlier ``index()`` call and expecting a following ``index()`` to
        pick up the addition will instead keep serving the stale maps —
        there is no cheap, reliable way to detect an in-place list mutation
        to invalidate on. This is safe because every real producer already
        treats a snapshot's collections as fixed once built, and a caller
        that does change a collection in place calls
        :meth:`invalidate_indexes` before the next lookup.
        """
        if self._type_by_name is not None:
            return
        d = self.declarations
        maps = build_snapshot_indexes(
            d.functions, d.variables, d.types, f"{self.library}@{self.version}"
        )
        self._func_by_mangled, self._var_by_mangled, self._type_by_name = maps

    def invalidate_indexes(self) -> None:
        """Drop the lookup indexes so the next lookup rebuilds them from the
        current collections (after a declaration was removed or respelled)."""
        self._func_by_mangled = self._var_by_mangled = self._type_by_name = None

    @property
    def declarations(self) -> Declarations:
        """This snapshot's declaration store (inside ``semantic_ir``)."""
        ir = self.semantic_ir
        store = ir.declarations if ir is not None else None
        assert store is not None  # attached in __post_init__/__setattr__
        return store

    @property
    def canonical_ir(self) -> SemanticIR | None:
        """The canonical occurrences alone (no declaration store), or
        ``None`` when no normalizer ran -- what ``semantic_ir`` was before
        the IR took over the declarations."""
        ir = self.semantic_ir
        return ir.unattached() if ir is not None and ir.canonical else None

    def __setattr__(self, name: str, value: object) -> None:
        # A snapshot's IR always owns this snapshot's declarations: an IR a
        # normalizer produced (no store yet) is attached on assignment, and
        # ``None`` means "no canonical facts", never "no declarations".
        object.__setattr__(self, name, _guard_assignment(self, name, value))

    @property
    def function_map(self) -> dict[str, Function]:
        if self._func_by_mangled is None:
            self.index()
        assert self._func_by_mangled is not None
        return self._func_by_mangled

    @property
    def variable_map(self) -> dict[str, Variable]:
        if self._var_by_mangled is None:
            self.index()
        assert self._var_by_mangled is not None
        return self._var_by_mangled

    def var_by_mangled(self, mangled: str) -> Variable | None:
        return self.variable_map.get(mangled)

    def type_by_name(self, name: str) -> RecordType | None:
        """The record whose qualified name is *name*, or whose bare name is
        *name* when exactly one record carries it; ``None`` when absent or
        when a bare *name* is ambiguous across scopes."""
        if self._type_by_name is None:
            self.index()
        assert self._type_by_name is not None
        return self._type_by_name.get(name)


install_lazy_graph_field(AbiSnapshot, "surface_graph")  # decoded on first read
install_lazy_graph_field(
    AbiSnapshot, "semantic_ir"
)  # ADR-062 D18 (model/lazy_declarations.py)


install_removed_declaration_fields(AbiSnapshot)
