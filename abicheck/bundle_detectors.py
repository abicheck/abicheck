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

"""Bundle cross-library change detectors (split from :mod:`abicheck.bundle`).

Implements the individual ``_detect_*`` finding-producers
:func:`abicheck.bundle.compare_bundle`/:func:`abicheck.bundle.audit_bundle` (removed)
orchestrate that don't belong to the manifest-drift/SONAME-skew cluster:
structural (library added/removed), intra-dependency-removed,
intra-dependency-unresolved (the audit-mode sibling of intra-dependency-
removed), intra-dependency-signature-changed, intra-type-changed,
provider-changed, and version-drift -- plus the one heuristic
(:func:`_is_public_surface_symbol`) only these detectors need.

The manifest-drift/SONAME-skew detectors and the system-provider/system-
symbol/system-version/ELF-magic/namespace-stripping primitives several of
*these* detectors depend on live in the sibling
:mod:`abicheck.bundle_detector_heuristics` instead -- this module imports
what it needs from there. Splitting the two purely mechanical detector
groups apart (rather than keeping every ``_detect_*`` function in one
file) is what keeps *both* new files under the AI-readiness 800-line
production cap; a single combined file would have landed at ~1200 lines
with no existing debt-ledger entry to place it under (G38 Phase 15's
file-split prerequisite -- see
``docs/contribute/plans/g38-bundle-facts-model-and-multibuild-comparability.md``).
A mechanical extraction (unchanged function bodies) from ``bundle.py``,
the same reason ``bundle_manifest.py``/``bundle_models.py``/
``bundle_resolution_reachability.py``/``bundle_soname.py`` were already
split out of that module before it. ``bundle.py`` re-exports every name
here that an existing test or caller imports directly (``from
abicheck.bundle import ...``) for back-compat -- new code should import
from here directly.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .binary_utils import _canonical_library_key
from .bundle_detector_heuristics import (
    DEFAULT_SYSTEM_SYMBOLS,
    _import_is_external,
    _looks_system_symbol,
    _strip_namespace_prefix,
)
from .bundle_models import (
    PROMOTABLE_C_BOUNDARY_SIGNATURE_BREAK_KINDS,
    BundleFinding,
    BundleSnapshot,
    consumer_resolves_via_provider as _consumer_resolves_via_provider,
    diff_change_is_breaking as _diff_change_is_breaking,
)
from .bundle_resolution_reachability import (
    cached_reachable_intra_libraries as _cached_reachable_intra_libraries,
    reachable_intra_libraries as _reachable_intra_libraries,
)
from .bundle_soname import soname_matches_providers
from .checker_types import DiffResult
from .elf_metadata import ElfSymbol, SymbolBinding
from .model.change_catalog.kinds import ChangeKind
from .policy.classification import Verdict, policy_kind_sets
from .workflows.bundle_import_evidence import (
    classify_unresolved_import,
    extra_needed_all_system,
)
from .workflows.bundle_runtime_evidence import (
    load_runtime_libraries,
    runtime_export_match,
)

if TYPE_CHECKING:
    from .bundle_manifest import InstantiationManifest


def _detect_library_structural_changes(
    old: BundleSnapshot,
    new: BundleSnapshot,
) -> list[BundleFinding]:
    """Detect libraries that appeared or disappeared.

    Only emits :class:`ChangeKind.BUNDLE_LIBRARY_REMOVED` when the missing
    library exported at least one symbol consumed by a surviving sibling
    in the old bundle — that is, the removal actually breaks the bundle's
    internal contract. A removal that broke nothing internally is handled
    by the existing ``--fail-on-removed-library`` flow.
    """
    findings: list[BundleFinding] = []
    old_names = set(old.libraries)
    new_names = set(new.libraries)

    for added in sorted(new_names - old_names):
        findings.append(
            BundleFinding(
                kind=ChangeKind.BUNDLE_LIBRARY_ADDED,
                symbol=added,
                description=f"New library {added} appears in the bundle.",
                provider_library=added,
            ),
        )

    for removed in sorted(old_names - new_names):
        # Was the removed lib actually depended on by a surviving sibling?
        # Only emit a bundle finding when the removal actually breaks the
        # internal contract. Stand-alone library removal is handled by
        # the existing --fail-on-removed-library flow.
        old_meta = old.metadata.get(removed)
        consumers: list[str] = []
        if old_meta is not None:
            exports = {s.name for s in old_meta.symbols}
            for sib_name, sib_meta in old.metadata.items():
                if sib_name == removed or sib_name not in new.metadata:
                    continue
                if any(imp.name in exports for imp in sib_meta.imports):
                    consumers.append(sib_name)
        if not consumers:
            continue
        findings.append(
            BundleFinding(
                kind=ChangeKind.BUNDLE_LIBRARY_REMOVED,
                symbol=removed,
                description=(
                    f"Library {removed} removed from the bundle; "
                    f"depended on by: {', '.join(sorted(consumers))}"
                ),
                provider_library=removed,
                affected_libraries=consumers,
            ),
        )

    return findings


def _detect_intra_dep_removed(
    old: BundleSnapshot,
    new: BundleSnapshot,
    system_providers: set[str],
    explicit_providers: set[str],
) -> list[BundleFinding]:
    """Find imports in the new bundle that no sibling provides.

    Excludes imports satisfied by system libraries (out of bundle scope by
    design). Classification uses provider/version evidence first
    (:func:`_import_is_external`) and the symbol-name allow-list
    (``DEFAULT_SYSTEM_SYMBOLS`` / ``_looks_system_*``) as a fallback.
    Excludes weak imports (linker treats unresolved weak as 0/NULL).

    **``ever_provided_in_bundle`` is a precondition, not a heuristic
    input.** This kind is defined as a diff-confirmed removal -- it is
    ``BREAKING``, and its description asserts that runtime load *will*
    fail. Both claims rest entirely on a version-compatible in-bundle
    sibling having provided this symbol to *this* consumer in ``old``
    (checked via reachability, not merely a same-named provider existing
    somewhere in the old bundle -- an unrelated consumer's own old
    provider must not veto a different consumer's always-external
    dependency, nor may a provider whose version could never have
    satisfied this consumer's own reference). When it did not, no
    intra-bundle dependency was removed, because none ever existed: the
    import was satisfied from outside the bundle before this release and
    is equally satisfied from outside it now. Such a symbol is therefore
    never reported under this kind; it is suppressed when the outward
    DT_NEEDED evidence or the symbol-name allow-list accounts for it, and
    otherwise downgraded to ``BUNDLE_UNRESOLVED_INTRA_DEPENDENCY``
    (``COMPATIBLE_WITH_RISK``), the kind that deliberately claims no
    diff confirmation.

    That precondition used to be computed and then consulted only *inside*
    the allow-list branch, where an unrelated guard could keep it from ever
    being read. Intel MKL is the case that exposed it: every ``libmkl_*.so``
    carries zero DT_NEEDED, the branch's own non-empty ``extra_needed``
    guard was therefore false, and all 293 of the bundle's ``fflush`` /
    ``sincos`` / ``MPI_Finalize`` imports -- none of which any MKL library
    ever exported, in either release -- fell through to the symbol-name
    allow-list and turned a compatible release into ``BREAKING`` / exit 4.
    See :func:`~abicheck.workflows.bundle_import_evidence.extra_needed_all_system`
    for the other half of that bug, which the audit-mode sibling shared.

    Once the removal *is* confirmed, a consumer's import is still treated as
    system-provided when every DT_NEEDED edge it carries that resolves
    *outside* the bundle is in the ``system_providers`` allow-list **and**
    the user explicitly named at least one of this consumer's remaining
    sonames via ``explicit_providers``. Absent that explicit assertion, a
    sibling provider and its DT_NEEDED edge could have been dropped by the
    same refactor that left this consumer needing libc -- so the
    symbol-name check still has to agree.
    """
    findings: list[BundleFinding] = []
    old_reachable_cache: dict[str, set[str]] = {}
    runtimes = load_runtime_libraries(explicit_providers)

    def _old_reachable(lib: str) -> set[str]:
        if lib not in old_reachable_cache:
            old_reachable_cache[lib] = _reachable_intra_libraries(old, lib)
        return old_reachable_cache[lib]

    for symbol, consumers in new.resolution.consumers.items():
        providers = new.resolution.providers_for(symbol)
        if providers:
            continue  # someone in the bundle provides it
        old_all_providers = old.resolution.providers_for(symbol)
        for consumer in consumers:
            if consumer.weak:
                continue
            consumer_meta = new.metadata.get(consumer.library)
            if consumer_meta is None:
                continue
            # Did *this* consumer -- not merely some other consumer of the
            # same symbol name -- previously reach a *version-compatible*
            # old provider (docstring above; mirrors the audit-mode
            # sibling's identical compatibility rule)?
            if consumer.version:
                compatible_old = {
                    p.library
                    for p in old_all_providers
                    if p.version == consumer.version
                }
            else:
                compatible_old = {p.library for p in old_all_providers if p.is_default}
            ever_provided_in_bundle = bool(
                compatible_old
                and consumer.library in old.libraries
                and compatible_old & _old_reachable(consumer.library)
            )
            extra_needed = new.resolution.extra_needed.get(consumer.library, [])
            runtime = runtime_export_match(runtimes, consumer, symbol, extra_needed)
            if runtime is not None and runtime[0]:
                continue
            if runtime is None and _import_is_external(consumer, consumer_meta, new):
                continue
            runtime_mismatch = runtime[1] if runtime else None
            outward_edges_all_system = extra_needed_all_system(
                consumer.library, new.resolution, system_providers
            )

            if not ever_provided_in_bundle:
                # Nothing was removed (see the "`ever_provided_in_bundle` is
                # a precondition" paragraph in the docstring above), so what
                # remains is the separate question of whether this import is
                # accounted for at all -- which `workflows.
                # bundle_import_evidence` owns, together with the reason each answer rests
                # on.
                unresolved = classify_unresolved_import(
                    consumer,
                    symbol,
                    old,
                    outward_edges_all_system=outward_edges_all_system,
                    needed=tuple(consumer_meta.needed),
                    runtime_mismatch=runtime_mismatch,
                )
                if unresolved is not None:
                    findings.append(unresolved)
                continue

            # A version-compatible sibling *did* provide this symbol to this
            # consumer in OLD and no longer does: a real, diff-confirmed
            # removal. Every non-intra DT_NEEDED on the allow-list AND the
            # user explicitly asserted a remaining soname -> trust the
            # assertion. Otherwise fall through to the symbol-name check.
            if (
                runtime is None
                and outward_edges_all_system
                and extra_needed
                and any(
                    soname_matches_providers(e, explicit_providers)
                    for e in extra_needed
                )
            ):
                continue
            if runtime is None and (
                symbol in DEFAULT_SYSTEM_SYMBOLS or _looks_system_symbol(symbol)
            ):
                continue
            findings.append(
                BundleFinding(
                    kind=ChangeKind.BUNDLE_INTRA_DEP_REMOVED,
                    symbol=symbol,
                    description=(
                        f"{consumer.library} imports "
                        f"{symbol + '@' + consumer.version if consumer.version else symbol}. "
                        "A reachable provider in the old SDK satisfied the import. "
                        "No provider was found in the new SDK. "
                        f"DT_NEEDED: {', '.join(consumer_meta.needed) or 'none recorded'}. "
                        "Loading now requires a provider outside the supplied SDK."
                        + (
                            f" Supplied runtime {runtime_mismatch} lacks the required export."
                            if runtime_mismatch
                            else ""
                        )
                    ),
                    consumer_library=consumer.library,
                    affected_libraries=[consumer.library],
                ),
            )
    return findings


# Linker/runtime-synthesized per-object symbols present, under their own
# independent definition, in virtually every ELF shared object (crt/glibc
# start files, the toolchain's implicit array markers). Each library gets
# its own copy from its own crt object -- this is normal ELF plumbing, not
# an ownership collision -- so _detect_duplicate_providers excludes them
# rather than flagging one on every multi-library artifact set.
_LINKER_SYNTHESIZED_SYMBOLS: frozenset[str] = frozenset(
    {
        "_edata",
        "_end",
        "__bss_start",
        "__bss_start__",
        "_end__",
        "_init",
        "_fini",
        "_start",
        "_DYNAMIC",
        "_GLOBAL_OFFSET_TABLE_",
        "__dso_handle",
        "_IO_stdin_used",
        "__data_start",
        "data_start",
        "__environ",
        "environ",
        "__gmon_start__",
        "__TMC_END__",
        "__preinit_array_start",
        "__preinit_array_end",
        "__init_array_start",
        "__init_array_end",
        "__fini_array_start",
        "__fini_array_end",
        "__JCR_LIST__",
        "__JCR_END__",
    }
)


def _ambiguous_owners(snapshot: BundleSnapshot) -> dict[str, dict[str, str]]:
    """Per symbol, the libraries whose definitions compete: ``identity -> library``.

    Only symbols with two or more competing owners are listed. A definition
    competes when a consumer could bind to it or to the other one:

    * It is strong (``STB_GLOBAL``) and default. A weak or ``STB_GNU_UNIQUE``
      copy is ordinary C++ vague linkage that every DSO is meant to carry.
    * It is not linker-made (:data:`_LINKER_SYNTHESIZED_SYMBOLS`), a
      ``std::`` name, or a libc entry point such as ``malloc``, which a
      library replaces on purpose.
    * Its version node does not already tell the two apart: a consumer linked
      against ``foo@@A_1`` never binds to ``foo@@B_1``.
    * Its library can be linked against: it has a ``DT_SONAME``, or a sibling
      needs it. A module that is only ``dlopen``-ed has neither, and modules
      of one host share their entry-point names by design.

    Libraries with the same SONAME, apart from its version suffix, are one
    owner: the loader maps one of them, whatever the files are called.
    """
    needed = {n for edges in snapshot.resolution.intra_needed.values() for n in edges}
    identity: dict[str, str] = {}
    for name, meta in snapshot.metadata.items():
        if meta.soname:
            identity[name] = _canonical_library_key(Path(meta.soname))
        elif name in needed:
            identity[name] = name
    out: dict[str, dict[str, str]] = {}
    for symbol, providers in snapshot.resolution.provides.items():
        if len(providers) < 2 or (
            symbol in _LINKER_SYNTHESIZED_SYMBOLS
            or symbol in DEFAULT_SYSTEM_SYMBOLS
            or _looks_system_symbol(symbol)
        ):
            continue
        by_version: dict[str, dict[str, str]] = {}
        for p in sorted(providers, key=lambda p: p.library):
            if (
                p.is_default
                and p.binding == SymbolBinding.GLOBAL
                and p.library in identity
            ):
                by_version.setdefault(p.version, {}).setdefault(
                    identity[p.library], p.library
                )
        # An unversioned definition satisfies any reference, so it competes
        # with every version; without one, only equal versions compete.
        groups = list(by_version.values())
        if "" in by_version:
            groups = [{k: v for g in groups for k, v in g.items()}]
        owners = {k: v for g in groups if len(g) > 1 for k, v in g.items()}
        if owners:
            out[symbol] = owners
    return out


def _detect_duplicate_providers(
    new: BundleSnapshot, old: BundleSnapshot | None = None
) -> list[BundleFinding]:
    """Flag a symbol that two or more libraries of *new* define competitively
    (:func:`_ambiguous_owners`), so load order decides which one is used.

    With *old* (a comparison), only an ambiguity this release adds is
    reported: one that was absent, or that had fewer owners. Without it (the
    ``compare --no-baseline DIR`` audit), every ambiguity is reported.
    """
    before = _ambiguous_owners(old) if old is not None else {}
    findings: list[BundleFinding] = []
    for symbol, owners in sorted(_ambiguous_owners(new).items()):
        if len(owners) <= len(before.get(symbol, ())):
            continue
        libs = sorted(owners.values())
        old_value = None
        history = ""
        if old is not None:
            had = sorted({p.library for p in old.resolution.providers_for(symbol)})
            old_value = ", ".join(had) or None
            history = (
                f" In the old release it was exported by {old_value}."
                if had
                else " No library exported it in the old release."
            )
        findings.append(
            BundleFinding(
                kind=ChangeKind.BUNDLE_DUPLICATE_PROVIDER,
                symbol=symbol,
                description=(
                    f"{symbol} is exported as a strong default definition by "
                    f"{len(libs)} libraries of this release "
                    f"({', '.join(libs)}). Which one a consumer uses depends "
                    f"on load order.{history}"
                ),
                old_value=old_value,
                new_value=", ".join(libs),
                affected_libraries=libs,
            ),
        )
    return findings


def _detect_manifest_ownership(
    new: BundleSnapshot,
    manifest: InstantiationManifest,
) -> list[BundleFinding]:
    """Manifest promises *new* alone does not keep (``compare --no-baseline
    DIR --instantiation-manifest``).

    The same matching as the two-sided :func:`~abicheck.bundle_detector_heuristics.
    _detect_manifest_drift`. With no old side nothing can have been removed,
    so the kind is ``BUNDLE_MANIFEST_ENTRY_UNSATISFIED``.
    """
    from .bundle_detector_heuristics import _manifest_ownership_findings

    return _manifest_ownership_findings(
        new,
        manifest,
        kind=ChangeKind.BUNDLE_MANIFEST_ENTRY_UNSATISFIED,
        scope_desc="this release",
    )


def _detect_intra_dep_signature_changed(
    new: BundleSnapshot,
    diff_by_library: dict[str, DiffResult],
    policy: str = "strict_abi",
) -> list[BundleFinding]:
    """Promote provider-side signature changes to consumer-side findings.

    For each confirmed *promotable* C-boundary signature break
    (:data:`~abicheck.bundle_models.PROMOTABLE_C_BOUNDARY_SIGNATURE_BREAK_
    KINDS`, a strict subset of ``CONFIRMED_C_BOUNDARY_SIGNATURE_BREAK_
    KINDS``), find siblings importing the symbol that *actually resolve it
    against this provider* (:func:`_consumer_resolves_via_provider`),
    emitting one finding per (consumer, symbol) pair. *policy*: a
    named-policy demotion and a ``--policy-file`` override on the diff are
    both honored, via :func:`_diff_change_is_breaking`. Scanned including
    ``diff.out_of_surface_changes`` (G38 Phase 14): a headerless break
    demoted by ``--scope-public-headers`` still breaks the bundle's own
    linkage contract (``docs/use/multi-binary.md``).
    """
    findings: list[BundleFinding] = []
    seen: set[tuple[str, str, str]] = set()
    relevant_kinds = PROMOTABLE_C_BOUNDARY_SIGNATURE_BREAK_KINDS
    policy_sets = policy_kind_sets(policy)
    reachable_cache: dict[str, set[str]] = {}

    def _reachable(lib: str) -> set[str]:
        return _cached_reachable_intra_libraries(new, reachable_cache, lib)

    for provider_lib, diff in diff_by_library.items():
        for change in diff.changes + diff.out_of_surface_changes:
            if change.kind not in relevant_kinds:
                continue
            if not _diff_change_is_breaking(diff, change, policy_sets):
                continue
            consumers = new.resolution.consumers_of(change.symbol)
            consumer_libs = sorted(
                {
                    c.library
                    for c in consumers
                    if c.library != provider_lib
                    and _consumer_resolves_via_provider(
                        new, c, provider_lib, change.symbol, _reachable(c.library)
                    )
                }
            )
            if not consumer_libs:
                continue
            for consumer_lib in consumer_libs:
                key = (consumer_lib, provider_lib, change.symbol)
                if key in seen:
                    continue
                seen.add(key)
                findings.append(
                    BundleFinding(
                        kind=ChangeKind.BUNDLE_INTRA_DEP_SIGNATURE_CHANGED,
                        symbol=change.symbol,
                        description=(
                            f"{consumer_lib} calls {change.symbol} (mangled name "
                            f"unchanged) but {provider_lib} altered its DWARF "
                            f"signature. Calling convention is now mismatched."
                        ),
                        consumer_library=consumer_lib,
                        provider_library=provider_lib,
                        old_value=change.old_value,
                        new_value=change.new_value,
                        affected_libraries=[consumer_lib],
                    ),
                )
    return findings


def _detect_intra_type_changed(
    new: BundleSnapshot,
    diff_by_library: dict[str, DiffResult],
) -> list[BundleFinding]:
    """Detect a type layout change that crosses a DSO boundary.

    Conservative heuristic: a ``type_*_changed`` against type ``T`` in
    library A counts as cross-DSO iff *some other library B* in the bundle
    exports a symbol whose name contains ``T`` (template instantiation,
    mangled signature reference). Catches the ``detail::``-style
    pattern where a type defined in core leaks into algo's mangled
    symbols. Misses extern-C function pointers that pass struct
    references (would require type-graph propagation from DWARF, future
    work — out of scope for ADR-023 first cut). Scanned including
    ``diff.out_of_surface_changes`` (G38 Phase 14, rationale in
    ``_detect_intra_dep_signature_changed``'s own docstring).

    Reachability scope (ADR-027 A3 / D3.2 limitation). The public-vs-internal
    split below is computed from ``ElfMetadata.symbols``, which is parsed from
    ``.dynsym`` and therefore holds only **exported** (GLOBAL/WEAK,
    non-hidden) definitions — LOCAL and hidden symbols are not retained
    (``elf_metadata._parse_dynsym``). Consequently a consumer that references
    the changed type **only** from its own internal/hidden functions leaves no
    trace here: no exported symbol carries the type name, ``consumer_reach``
    stays empty, and no finding is emitted for that consumer. The
    ``internal_hit`` (demote-to-risk) branch therefore fires only for inputs
    whose snapshots happen to carry local symbols (e.g. relocatable objects or
    DWARF-derived graphs); detecting purely internal cross-DSO references from
    a stripped shared object would require retaining non-exported symbols or a
    full type graph, deliberately out of scope (documented per the ADR-027
    review — the conservative miss is preferred over a parser/schema change
    with broad blast radius).
    """
    findings: list[BundleFinding] = []
    # Dedup: one finding per (consumer, provider, type) triple — multiple
    # low-level changes (size + alignment + field-removed) against the
    # same type would otherwise emit N copies of the same cross-DSO break.
    seen: set[tuple[str, str, str]] = set()
    type_kinds = {
        ChangeKind.TYPE_SIZE_CHANGED,
        ChangeKind.TYPE_ALIGNMENT_CHANGED,
        ChangeKind.TYPE_FIELD_REMOVED,
        ChangeKind.TYPE_FIELD_OFFSET_CHANGED,
        ChangeKind.TYPE_FIELD_TYPE_CHANGED,
        ChangeKind.TYPE_BASE_CHANGED,
        ChangeKind.TYPE_VTABLE_CHANGED,
        ChangeKind.INTERNAL_TYPE_LEAKS_VIA_PUBLIC_API,
    }
    for provider_lib, diff in diff_by_library.items():
        for change in diff.changes + diff.out_of_surface_changes:
            if change.kind not in type_kinds:
                continue
            type_name = change.symbol
            # Look for the type name embedded in another library's symbols.
            # ADR-027 A3/D3.2 reachability filter: classify each consumer match
            # as reaching its *public* surface (the type leaks into a symbol the
            # consumer itself exports — full-confidence cross-DSO break) vs only
            # its *internal* surface (the type appears only in the consumer's
            # local/hidden symbols — demoted to risk, not dropped, because the
            # consumer does not re-expose the type across the boundary).
            stripped = _strip_namespace_prefix(type_name)
            consumer_reach: dict[str, bool] = {}  # consumer -> reaches public surface
            for sib_name, sib_meta in new.metadata.items():
                if sib_name == provider_lib:
                    continue
                public_hit = False
                internal_hit = False
                for sym in sib_meta.symbols:
                    if stripped and stripped in sym.name:
                        if _is_public_surface_symbol(sym):
                            public_hit = True
                            break
                        internal_hit = True
                if public_hit or internal_hit:
                    consumer_reach[sib_name] = public_hit
            for consumer_lib in sorted(consumer_reach):
                key = (consumer_lib, provider_lib, type_name)
                if key in seen:
                    continue
                seen.add(key)
                on_public = consumer_reach[consumer_lib]
                finding = BundleFinding(
                    kind=ChangeKind.BUNDLE_INTRA_TYPE_CHANGED,
                    symbol=type_name,
                    description=(
                        f"{provider_lib} changed type {type_name}; the type "
                        f"is reachable from {consumer_lib}'s exported symbols. "
                        f"{consumer_lib}'s ABI looks unchanged in isolation, "
                        f"but every cross-DSO use of {type_name} is affected."
                    ),
                    consumer_library=consumer_lib,
                    provider_library=provider_lib,
                    affected_libraries=[consumer_lib],
                )
                if not on_public:
                    # Consumer uses the type only internally → demote (disclosed,
                    # never dropped): the cross-DSO change cannot reach the
                    # consumer's own public ABI surface.
                    finding.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
                    finding.modulation_reason = "consumer-internal-use"
                    finding.modulation_rule = "bundle-reachability"
                    finding.description = (
                        f"{provider_lib} changed type {type_name}; {consumer_lib} "
                        f"references it only via internal (non-exported) symbols, "
                        f"so the change does not reach {consumer_lib}'s public ABI "
                        f"surface — review, but not a confirmed cross-DSO break."
                    )
                findings.append(finding)
    return findings


def _is_public_surface_symbol(sym: ElfSymbol) -> bool:
    """True when *sym* is part of a library's exported public ABI surface.

    A defined GLOBAL/WEAK symbol with default/protected visibility is reachable
    by external consumers; LOCAL binding or hidden/internal visibility is not
    (it is the DSO's private implementation). Used by the A3 reachability filter
    to tell a real cross-DSO break from an internal-only type reference.
    """
    if sym.binding not in (SymbolBinding.GLOBAL, SymbolBinding.WEAK):
        return False
    return sym.visibility in ("default", "protected")


def _detect_provider_changed(
    old: BundleSnapshot,
    new: BundleSnapshot,
    diff_by_library: dict[str, DiffResult],
) -> list[BundleFinding]:
    """Detect symbol provider migration within the bundle.

    The export graphs decide the move: library A exported the symbol in OLD
    and no longer does, and a library that did not export it in OLD does in
    NEW. A's own diff must name the symbol, under any kind: which kind a lost
    export gets depends on the evidence (``func_removed`` without headers,
    ``func_visibility_changed`` while the header still declares it, their
    variable counterparts), so a list of kinds here would tie the finding to
    one evidence level. A suppressed change names nothing.

    Scanned including ``diff.out_of_surface_changes`` (G38 Phase 14), and with
    no reachability requirement, unlike its two siblings: a provider move
    breaks an external consumer exactly as much as a sibling (ADR-023).
    """
    findings: list[BundleFinding] = []
    seen: set[str] = set()
    for old_lib, diff in diff_by_library.items():
        for change in diff.changes + diff.out_of_surface_changes:
            symbol = change.symbol
            if symbol in seen:
                continue
            before = {p.library for p in old.resolution.providers_for(symbol)}
            if old_lib not in before:
                continue
            after = dict.fromkeys(
                p.library for p in new.resolution.providers_for(symbol)
            )
            new_lib = next((lib for lib in after if lib not in before), None)
            if old_lib in after or new_lib is None:
                continue
            seen.add(symbol)
            findings.append(
                BundleFinding(
                    kind=ChangeKind.BUNDLE_PROVIDER_CHANGED,
                    symbol=symbol,
                    description=(
                        f"Symbol {symbol} moved from {old_lib} to {new_lib} within "
                        f"the bundle. Downstream consumers with DT_NEEDED on "
                        f"{old_lib} only resolve transitively if their dependency "
                        f"chain reaches {new_lib}."
                    ),
                    provider_library=new_lib,
                    old_value=old_lib,
                    new_value=new_lib,
                    affected_libraries=[old_lib, new_lib],
                ),
            )
    return findings


def _detect_version_drift(
    old: BundleSnapshot,
    new: BundleSnapshot,
) -> list[BundleFinding]:
    """Detect gnu.version_d drift on intra-bundle imports.

    Compares each new-side consumer import's required version against the
    old-side provider's defined version for the same symbol. Emits one
    finding per symbol whose version moved.
    """
    findings: list[BundleFinding] = []

    # Build (symbol -> old default version) from old bundle.
    old_default_version: dict[str, str] = {}
    for sym_name, providers in old.resolution.provides.items():
        for prov in providers:
            if prov.version:
                old_default_version.setdefault(sym_name, prov.version)
                break

    new_default_version: dict[str, str] = {}
    for sym_name, providers in new.resolution.provides.items():
        for prov in providers:
            if prov.version:
                new_default_version.setdefault(sym_name, prov.version)
                break

    common = set(old_default_version) & set(new_default_version)
    for sym in sorted(common):
        if old_default_version[sym] == new_default_version[sym]:
            continue
        consumers = new.resolution.consumers_of(sym)
        consumer_libs = sorted({c.library for c in consumers})
        if not consumer_libs:
            continue
        findings.append(
            BundleFinding(
                kind=ChangeKind.BUNDLE_INTRA_DEP_VERSION_DRIFT,
                symbol=sym,
                description=(
                    f"Symbol {sym} now exported at version "
                    f"{new_default_version[sym]} (was {old_default_version[sym]}); "
                    f"siblings {', '.join(consumer_libs)} pick up the new version."
                ),
                old_value=old_default_version[sym],
                new_value=new_default_version[sym],
                affected_libraries=consumer_libs,
            ),
        )

    return findings
