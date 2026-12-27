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

"""Evidence-tier and confidence computation for a comparison.

This is *orchestration* logic, not filtering: it reads the per-detector results
produced by the registry plus the snapshots' available metadata and collapses
them into the analysis-depth tier, the confidence level, and coverage warnings
attached to the :class:`~abicheck.checker_types.DiffResult`. It previously lived
in ``diff_filtering`` (which only owns dedup/redundancy), forcing a cross-module
hop to follow the ``compare()`` flow; it now sits in its own module that both
``checker`` and the tests import directly.

The module depends only on the snapshot model and the policy enums, so it stays
at the bottom of the dependency graph (no cycle with ``checker``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from .detectors import DetectorResult
from .model import AbiSnapshot
from .model.evidence_status import Confidence, EvidenceTier
from .model.extraction_scope import extraction_scope_notes
from .model.header_exclusion_record import exclusions_are_symmetric

if TYPE_CHECKING:
    from .checker_types import DiffResult
    from .model.undeclared_export_census import UndeclaredExportCensus

__all__ = [
    "compute_confidence",
    "compute_confidence_and_census",
    "detector_disablement_warning",
    "_compute_confidence",
    "_detect_evidence_tiers",
    "_determine_evidence_tier",
    "_determine_confidence_level",
    "note_if_same_binary_compared",
]


def _detect_evidence_tiers(
    old: AbiSnapshot | None,
    new: AbiSnapshot,
) -> tuple[list[str], bool, bool, bool, bool, bool, bool]:
    """Detect which evidence tiers are available from the snapshots.

    Returns (tiers, has_elf, has_dwarf, has_dwarf_advanced, has_pe, has_macho, has_headers).

    *old* is ``None`` for a ``compare --no-baseline`` audit. Every question
    below is a *union* over the sides ("was this kind of evidence available
    anywhere in this run?"), so an absent baseline contributes nothing and
    the candidate's own evidence is the whole answer -- which is why each
    clause reads ``has_old and ...`` rather than substituting a stand-in
    snapshot for the missing side.
    """
    has_old = old is not None
    if old is None:
        # Never read: every use below is guarded by `has_old`. Bound so the
        # clauses stay readable (and type-check) without `assert`s.
        old = new
    has_elf = (has_old and old.elf is not None) or new.elf is not None
    from .model.debug_evidence import debug_info_evidence

    old_debug = debug_info_evidence(old if has_old else None)
    new_debug = debug_info_evidence(new)
    has_dwarf = old_debug.basic or new_debug.basic
    has_dwarf_advanced = old_debug.advanced or new_debug.advanced
    has_pe = (has_old and getattr(old, "pe", None) is not None) or (
        getattr(new, "pe", None) is not None
    )
    has_macho = (has_old and getattr(old, "macho", None) is not None) or (
        getattr(new, "macho", None) is not None
    )
    # HEADER_AWARE requires that the surface was actually parsed from public
    # headers (castxml/AST). DWARF-only and symbols-only dumps populate the
    # same functions/types lists, so the mere presence of declarations is not
    # evidence of header analysis — only the ``from_headers`` provenance flag
    # set by the dumper distinguishes them. When a snapshot carries any
    # binary-derived metadata (ELF/PE/Mach-O/DWARF) but no ``from_headers``
    # flag, its surface came from DWARF or the symbol table, not headers.
    # A snapshot with no binary metadata at all is a pure in-memory/header
    # surface (the library-API and unit-test construction path), so the
    # presence of declarations is taken as header-level evidence there.
    from_headers = bool(
        (has_old and getattr(old, "from_headers", False))
        or getattr(new, "from_headers", False)
    )
    has_declarations = bool(
        (
            has_old
            and (
                old.declarations.functions
                or old.declarations.types
                or old.declarations.enums
                or old.declarations.typedefs
                or old.declarations.variables
            )
        )
        or new.declarations.functions
        or new.declarations.types
        or new.declarations.enums
        or new.declarations.typedefs
        or new.declarations.variables
    )
    has_binary_metadata = (
        has_elf
        or has_pe
        or has_macho
        or has_dwarf
        or has_dwarf_advanced
        or (has_old and getattr(old, "elf_only_mode", False))
        or getattr(new, "elf_only_mode", False)
    )
    if from_headers:
        has_headers = True
    elif has_binary_metadata:
        has_headers = False
    else:
        has_headers = has_declarations

    tiers: list[str] = []
    if has_elf:
        tiers.append("elf")
    if has_dwarf:
        tiers.append("dwarf")
    if has_dwarf_advanced:
        tiers.append("dwarf_advanced")
    if has_headers:
        tiers.append("header")
    if has_pe:
        tiers.append("pe")
    if has_macho:
        tiers.append("macho")

    return tiers, has_elf, has_dwarf, has_dwarf_advanced, has_pe, has_macho, has_headers


def _determine_evidence_tier(
    has_dwarf: bool,
    has_dwarf_advanced: bool,
    has_headers: bool,
) -> EvidenceTier:
    """Collapse the raw evidence booleans into the canonical analysis tier.

    See :class:`EvidenceTier` for the semantics of each level. Header/AST
    surface always wins (it is the richest signal); DWARF debug info is the
    middle tier; everything else (symbol-table-only ELF/PE/Mach-O) is the
    floor.
    """
    if has_headers:
        return EvidenceTier.HEADER_AWARE
    if has_dwarf or has_dwarf_advanced:
        return EvidenceTier.DWARF_AWARE
    return EvidenceTier.ELF_ONLY


def header_computes_layout(snap: AbiSnapshot | None) -> bool:
    """Whether *snap*'s header-derived surface carries record layout that the
    header frontend itself computed (size, alignment, field offsets).

    CastXML runs a real layout pass, and the header-derived records it emits
    carry it. A bare clang ``-ast-dump=json`` parse does not (its records keep
    ``size_bits`` unset), so any other frontend, including a hybrid whose
    clang-only records are unsized, counts only when some declared record
    carries a size -- which is what the optional layout companion leaves behind.
    """
    if snap is None or not getattr(snap, "from_headers", False):
        return False
    if snap.ast_producer == "castxml":
        return True
    return any(t.size_bits is not None for t in snap.declarations.types)


def side_has_layout_evidence(snap: AbiSnapshot | None) -> bool:
    """Whether one compared side carries record-layout evidence at all: DWARF
    layout (basic or advanced) or a header frontend that computes layout."""
    from .model.debug_evidence import debug_info_evidence

    if snap is None:
        return False
    debug = debug_info_evidence(snap)
    return debug.basic or debug.advanced or header_computes_layout(snap)


def _determine_confidence_level(
    has_elf: bool,
    has_dwarf: bool,
    has_pe: bool,
    has_macho: bool,
    has_headers: bool,
    detector_results: list[DetectorResult],
    warnings: list[str],
    *,
    has_layout_evidence: bool = False,
) -> Confidence:
    """Compute the confidence level based on available evidence and detector state.

    ``has_layout_evidence`` is true only when *every* compared side carries
    record-layout evidence (:func:`side_has_layout_evidence`). HIGH claims
    the layout-level comparison was made, so a header-plus-binary comparison
    reaches HIGH only with that evidence on both sides. Without it, a struct
    size or offset change is invisible and the verdict is capped at MEDIUM.
    The default ``False`` is the conservative answer: callers that cannot
    state layout evidence do not get HIGH.

    Appends appropriate warnings to *warnings* as a side effect.
    """
    if has_headers and (has_elf or has_dwarf or has_pe or has_macho):
        if has_layout_evidence:
            confidence = Confidence.HIGH
        else:
            confidence = Confidence.MEDIUM
            warnings.append(
                "Header analysis without record layout on every compared side: "
                "no DWARF layout and no header frontend that computes it (the "
                "clang frontend parses declarations but not struct layout, unless "
                "the layout companion ran), so struct size, alignment and field "
                "offset changes cannot be established; confidence capped at MEDIUM"
            )
    elif has_headers:
        confidence = Confidence.MEDIUM
        if not has_elf and not has_pe and not has_macho:
            warnings.append(
                "No binary metadata available; verdict is based on header analysis only"
            )
    elif has_dwarf and (has_elf or has_pe or has_macho):
        confidence = Confidence.MEDIUM
        if not has_headers:
            warnings.append("No header/AST data; type-level changes may be missed")
    elif has_elf or has_pe or has_macho:
        confidence = Confidence.LOW
        warnings.append(
            "Binary-only analysis without debug info; many ABI changes "
            "cannot be detected (struct layout, enum values, type changes)"
        )
    else:
        confidence = Confidence.LOW
        warnings.append("Very limited data available; results may be incomplete")

    # DWARF-specific degradation: DWARF was *expected* here but could not be
    # used. Deliberately keyed on `enabled and not not_evaluated`, not on
    # `enabled` alone (ADR-067 D3).
    #
    # `not_evaluated` says a detector's *supporting evidence was absent*, and
    # that is already accounted for above: the has_headers/has_elf/has_dwarf
    # rules are what decide the level, and "headers plus a binary, no DWARF
    # anywhere" is documented HIGH. Reading it here would degrade the
    # confidence of every ordinary headers-plus-ELF comparison of two
    # stripped binaries -- a broad, user-visible verdict change that D3's
    # reporting distinction is explicitly not allowed to make. (Before the
    # `dwarf` detector had a support gate at all it was unconditionally
    # `enabled=True`, so this branch was unreachable for it; moving its two
    # in-body "nothing to compare" returns onto the registry's own
    # `requires_support` mechanism is what first made it reachable, and the
    # Windows lane's stripped-vs-debug scenario is what caught it.)
    #
    # The branch stays for the case it was written for: a detector that was
    # supported, ran, and was disabled for some other reason -- there, the
    # evidence really was expected and really is missing.
    dwarf_detector = next(
        (dr for dr in detector_results if dr.name == "dwarf"),
        None,
    )
    if (
        dwarf_detector
        and not dwarf_detector.enabled
        and not getattr(dwarf_detector, "not_evaluated", False)
    ):
        if confidence == Confidence.HIGH:
            confidence = Confidence.MEDIUM

    return confidence


def detector_disablement_warning(name: str, coverage_gap: str) -> str:
    """The one spelling of a "detector X did not run" coverage warning.

    ``coverage_warnings`` is a deliberately heterogeneous list: it mixes
    *material* limitations on what the comparison could conclude (an
    ``--exclude-header`` omission, a same-binary comparison) with the routine
    fact that a platform detector did not apply -- on an ELF comparison the
    PE, Mach-O, kABI, SYCL and CPython-extension detectors are disabled on
    every run, forever, and always will be.

    A consumer that must tell those apart -- the PR comment does, because
    "there is a material limitation here" is its posting trigger and routine
    inapplicability must not fire it -- may subtract the entries this
    function produces, reconstructing them from the structured
    ``detectors[]`` ledger (``name`` + ``coverage_gap``) that the report
    already carries. Factored out so that reconstruction shares this one
    format string with the producer rather than *parsing* the rendered
    sentence to recover its meaning: a consumer that pattern-matched the
    prose would silently start mis-classifying the day the wording changed,
    and recovering semantics from human-readable text is exactly what a
    reporting layer must not do.
    """
    return f"Detector '{name}' disabled: {coverage_gap}"


#: Leading words of :func:`depth_exclusion_summary`'s line -- exported so a
#: compact renderer can drop the routine line without re-deriving it.
DEPTH_EXCLUSION_PREFIX = "Detectors not applicable at --depth "

_DEPTH_EXCLUSION_NAMES_SHOWN = 6


def depth_exclusion_summary(excluded: list[tuple[str, str]]) -> list[str]:
    """One coverage line per requested depth for detectors that did not run
    *only* because that explicitly requested ``--depth`` excludes the facts
    they need (``DetectorResult.excluded_by_depth``).

    *excluded* is ``(detector name, depth)`` pairs in report order. These
    are out of the requested scope, not an evidence gap, so they are stated
    once rather than one line each; every detector stays individually
    recorded in ``detectors[]`` (``excluded_by_depth``). Shared by the
    producer and :mod:`abicheck.report.evidence_summary`, which reconstructs
    the same line from the JSON ledger instead of parsing the prose.
    """
    by_depth: dict[str, list[str]] = {}
    for name, depth in excluded:
        by_depth.setdefault(depth, []).append(name)
    lines = []
    for depth, names in by_depth.items():
        shown = ", ".join(names[:_DEPTH_EXCLUSION_NAMES_SHOWN])
        more = ", …" if len(names) > _DEPTH_EXCLUSION_NAMES_SHOWN else ""
        noun = "detector" if len(names) == 1 else "detectors"
        lines.append(
            f"{DEPTH_EXCLUSION_PREFIX}{depth}: {len(names)} {noun} need "
            f"evidence the requested depth excludes ({shown}{more}); not an "
            "evidence gap -- listed per detector in the JSON report"
        )
    return lines


def compute_confidence(
    detector_results: list[DetectorResult],
    old: AbiSnapshot | None,
    new: AbiSnapshot,
) -> tuple[list[str], Confidence, list[str], EvidenceTier]:
    """:func:`compute_confidence_and_census` without the census block."""
    return compute_confidence_and_census(detector_results, old, new)[:4]


def compute_confidence_and_census(
    detector_results: list[DetectorResult],
    old: AbiSnapshot | None,
    new: AbiSnapshot,
) -> tuple[
    list[str], Confidence, list[str], EvidenceTier, dict[str, dict[str, object]] | None
]:
    """Compute evidence tiers, confidence level, and coverage warnings.

    Returns (evidence_tiers, confidence, coverage_warnings, evidence_tier,
    undeclared_export_census). The last is the report's structured form of the
    undeclared-export coverage lines (:func:`undeclared_export_census_block`),
    computed from the same census so the export tables are read once.

    ``evidence_tier`` is the canonical, ordered analysis depth (see
    :class:`EvidenceTier`); ``evidence_tiers`` remains the raw list of
    available data sources for backward compatibility.

    Evidence tiers:
    - "elf": ELF metadata present and analyzed
    - "dwarf": DWARF debug info present
    - "header": Header/AST information (functions/types/enums)
    - "pe": PE metadata present
    - "macho": Mach-O metadata present

    Confidence:
    - "high": headers + at least one binary metadata source (ELF/DWARF/PE/Mach-O),
      AND record-layout evidence on every compared side (DWARF layout, or a
      header frontend that computes layout -- see :func:`header_computes_layout`)
    - "medium": headers without layout evidence on every side, or binary-only
      with ELF+DWARF
    - "low": binary-only without DWARF, or very limited data
    """
    tiers, has_elf, has_dwarf, has_dwarf_adv, has_pe, has_macho, has_headers = (
        _detect_evidence_tiers(old, new)
    )

    evidence_tier = _determine_evidence_tier(has_dwarf, has_dwarf_adv, has_headers)

    warnings: list[str] = []

    # Check for disabled detectors and generate warnings.
    # A detector excluded solely by the explicitly requested depth is
    # collapsed into one summary line; every other disablement keeps its own.
    depth_excluded: list[tuple[str, str]] = []
    for dr in detector_results:
        if not dr.enabled and dr.excluded_by_depth:
            depth_excluded.append((dr.name, dr.excluded_by_depth))
        elif not dr.enabled and dr.coverage_gap:
            warnings.append(detector_disablement_warning(dr.name, dr.coverage_gap))
    warnings.extend(depth_exclusion_summary(depth_excluded))

    warnings.extend(header_exclusion_warnings(old, new))
    from .compare.conflicting_debug_records import conflicting_record_warnings
    from .model.empty_header_surface import empty_header_surface_warnings
    from .model.header_exclusion_record import unparseable_header_warnings

    warnings.extend(unparseable_header_warnings(old, new))
    warnings.extend(empty_header_surface_warnings(old, new))
    warnings.extend(extraction_scope_notes(old, new))  # ADR-075 D3
    warnings.extend(snapshot_load_notices(old, new))  # ADR-062 D2
    warnings.extend(conflicting_record_warnings(old, new))
    censuses = undeclared_export_censuses(old, new)  # field report H5
    warnings.extend(undeclared_export_warnings(censuses))

    # Layout evidence must cover every compared side: a layout change is only
    # established when both sides' layouts are known. A baseline-less audit
    # (old is None) judges the candidate alone.
    sides = (new,) if old is None else (old, new)
    has_layout_evidence = all(side_has_layout_evidence(s) for s in sides)

    confidence = _determine_confidence_level(
        has_elf,
        has_dwarf,
        has_pe,
        has_macho,
        has_headers,
        detector_results,
        warnings,
        has_layout_evidence=has_layout_evidence,
    )

    census_block = undeclared_export_census_block(censuses)
    return tiers, confidence, warnings, evidence_tier, census_block


def undeclared_export_warnings(
    censuses: list[tuple[str, UndeclaredExportCensus]],
) -> list[str]:
    """The coverage lines of :func:`undeclared_export_censuses`' result: per
    side, one per guard macro, then the named-cause line."""
    from .model.undeclared_export_census import census_warnings

    notes: list[str] = []
    for side, census in censuses:
        notes.extend(census_warnings(side, census))
    return notes


def attach_coverage_reports(
    result: DiffResult,
    old: AbiSnapshot | None,
    new: AbiSnapshot,
    census_block: dict[str, dict[str, object]] | None,
) -> None:
    """Attach the structured coverage blocks ``compare()`` reports beside
    ``coverage_warnings``: the I4 edge-coverage report and the undeclared-
    export census (report schema 6.7, from
    :func:`compute_confidence_and_census`)."""
    from .compare.edge_query import edge_coverage_report
    from .compare.guarded_layouts import guarded_layout_warnings

    result.coverage_warnings.extend(guarded_layout_warnings(old, new))
    result.edge_coverage = edge_coverage_report(old, new)
    result.undeclared_export_census = census_block


def undeclared_export_census_block(
    censuses: list[tuple[str, UndeclaredExportCensus]],
) -> dict[str, dict[str, object]] | None:
    """The report's ``undeclared_export_census`` block: per side, the census
    behind the coverage lines, emitted under the same rule (only when at
    least one export is attributed to a guard macro or a named cause)."""
    from .model.undeclared_export_census import census_to_dict

    block = {
        side: census_to_dict(census) for side, census in censuses if census.attributed
    }
    return block or None


def undeclared_export_censuses(
    old: AbiSnapshot | None, new: AbiSnapshot
) -> list[tuple[str, UndeclaredExportCensus]]:
    """``(side, census)`` for each side with a captured export table and at
    least one undeclared export.

    Informational only (no finding, no exit-code effect). Reads a side only
    when it is header-aware and its export table was really captured
    (``elf.machine`` set), so an uncaptured table never reads as "everything
    undeclared". See :mod:`abicheck.model.undeclared_export_census`."""
    from .demangle import demangle_batch
    from .elf_symbol_filter import ALL_SYMBOL_TYPES, exported_symbol_names
    from .model.undeclared_export_census import census_undeclared_exports

    out: list[tuple[str, UndeclaredExportCensus]] = []
    for side, snap in (("old", old), ("new", new)):
        if snap is None or getattr(snap, "elf_only_mode", False):
            continue
        elf = getattr(snap, "elf", None)
        if elf is None or not getattr(elf, "machine", ""):
            continue
        exported = exported_symbol_names(elf, ALL_SYMBOL_TYPES, abi_relevant_only=True)
        declared: set[str] = set()
        for decl_map in (snap.function_map, snap.variable_map):
            declared.update(decl_map)
            declared.update(d.name for d in decl_map.values())
        undeclared = exported - declared
        if not undeclared:
            continue
        census = census_undeclared_exports(
            undeclared,
            demangle_batch(sorted(undeclared)),
            getattr(snap, "live_preprocessor_hidden", None),
        )
        out.append((side, census))
    return out


def snapshot_load_notices(old: AbiSnapshot | None, new: AbiSnapshot) -> list[str]:
    """Each side's loader notices (``AbiSnapshot.load_notices``), labelled.

    Informational only: appended to ``coverage_warnings`` *after* they could
    influence nothing but the report -- a generation drift narrows what a
    derived result means, it never fails the run or moves the exit code.
    """
    notices: list[str] = []
    for side, snap in (("old", old), ("new", new)):
        for notice in getattr(snap, "load_notices", ()) or ():
            notices.append(f"{side} side: {notice}")
    return notices


#: Substring every header-exclusion warning shares, so a consumer can filter
#: `coverage_warnings` for this one the way `SAME_BINARY_WARNING_MARKER`
#: exists for its own.
HEADER_EXCLUSION_WARNING_MARKER = "--exclude-header"


def header_exclusion_warnings(old: AbiSnapshot | None, new: AbiSnapshot) -> list[str]:
    """What each side's ``--exclude-header`` patterns cost this comparison.

    ``--exclude-header``'s own help promises the omission is "reported as
    reduced evidence rather than as a removal". The second half held by
    construction -- one invocation applies the patterns to both sides, so a
    symmetrically excluded declaration is absent from both and no removal is
    manufactured. The first half was promised and never implemented: the
    patterns were applied before extraction and assurance saw the input, so a
    clean parse of what remained reported full header-aware assurance and a
    clean verdict over a surface nobody had looked at (Codex review).

    Two distinct warnings, because the asymmetric case is the dangerous one:

    * **Both sides, same patterns.** The ordinary use. The surface is
      narrower than the operand names and the verdict covers only what was
      parsed -- reduced evidence, no more.
    * **One side only, or differing patterns.** Reachable whenever a *stored*
      baseline was dumped under one set and the candidate under another,
      which no single invocation can prevent. Here the asymmetry itself can
      manufacture findings: a declaration excluded from OLD alone reads as
      newly added. Named explicitly so the reader can tell that apart from a
      real change.
    """
    old_patterns = tuple(getattr(old, "excluded_header_patterns", ()) or ())
    new_patterns = tuple(getattr(new, "excluded_header_patterns", ()) or ())
    if not old_patterns and not new_patterns:
        return []
    # The *same* comparison the comparability gate makes
    # (`model.header_exclusion_record.exclusions_are_symmetric`), not a second
    # one. This compared tuples while the gate compared sets, so a native
    # run's CLI order against a compat path's sorted record was accepted by
    # the gate and then reported here as differing exclusions whose findings
    # might be scope artefacts -- a false reduced-confidence diagnostic on a
    # pair the tool had just declared comparable (Codex review).
    #
    # Rendered sorted for the same reason the comparison ignores order: two
    # runs that excluded the same headers should not read differently.
    old_matching = getattr(old, "excluded_header_matching", "glob") or "glob"
    new_matching = getattr(new, "excluded_header_matching", "glob") or "glob"
    from .model.header_exclusion_record import (
        declared_header_paths,
        exclusion_asymmetry_is_vacuous,
    )

    if (
        old is not None
        and not exclusions_are_symmetric(
            old_patterns, new_patterns, old_matching, new_matching
        )
        # The same relaxation the comparability gate applies: a pattern only
        # one side achieved, matching no header the other side parsed.
        and not exclusion_asymmetry_is_vacuous(
            old_patterns,
            new_patterns,
            old_matching,
            new_matching,
            declared_header_paths(old),
            declared_header_paths(new),
        )
    ):
        return [
            f"Header exclusions differ between the two sides "
            f"({HEADER_EXCLUSION_WARNING_MARKER}): old "
            + (", ".join(sorted(old_patterns)) or "(none)")
            + "; new "
            + (", ".join(sorted(new_patterns)) or "(none)")
            + ". Anything only an excluded header declared was not observed "
            "on that side, so a difference reported here may be the "
            "asymmetry rather than a change."
        ]
    return [
        f"Headers matching {', '.join(sorted(set(old_patterns) | set(new_patterns)))} were excluded from "
        f"the "
        f"parsed surface ({HEADER_EXCLUSION_WARNING_MARKER}); anything only "
        f"they declared was not observed, on either side."
    ]


# Back-compat alias: the function was historically named ``_compute_confidence``
# and imported under that name by checker and tests.
_compute_confidence = compute_confidence


#: Substring every ``note_if_same_binary_compared`` message shares, regardless
#: of which variant fires -- the one stable marker a consumer can filter
#: `coverage_warnings` on to isolate this specific warning from the rest
#: (detector-disabled notices, missing-metadata notes), used by both
#: ``cli_compare_options.echo_coverage_warnings``'s ``-o oneline=...``
#: filter and ``junit_coverage_warnings``'s JUnit rendering.
SAME_BINARY_WARNING_MARKER = "byte-identical"


def note_if_same_binary_compared(
    result: DiffResult,
    *,
    old_snapshot_digest: str | None = None,
    new_snapshot_digest: str | None = None,
    old_binary_sha256: str | None = None,
    new_binary_sha256: str | None = None,
) -> None:
    """Append an L0 coverage warning when *result*'s two compared binaries
    are byte-for-byte identical.

    A side with no live operand is identified by *old_binary_sha256* /
    *new_binary_sha256*: the hash its stored dump recorded
    (``AbiSnapshot.binary_sha256``, ADR-090 D1(c)), so a stored dump and
    the same binary read as one binary here exactly as they do for the
    identical-pair exemption. Equal hashes fire the binary-level note;
    anything else falls through to the rules below unchanged.

    A comparison against the identical file content necessarily reports
    ``NO_CHANGE`` (there is nothing to diff), and that is the *correct*
    verdict for the bytes actually given -- but it silently reads the same
    as "these two builds genuinely have no ABI-visible differences" from
    the report alone. A user who intended to compare two distinct
    releases and instead passed a stale/duplicate artifact (a build that
    didn't actually rerun, a symlink resolving both `--old`/`--new` to the
    same file, a packaging step that copied the wrong binary) gets a clean
    report with no signal that the comparison itself couldn't have caught
    anything either way -- the under-reporting is silent specifically
    because the correct verdict and the "nothing was actually compared"
    case are indistinguishable without this warning.

    Uses ``LibraryMetadata.sha256`` (populated post-``compare()`` by each
    caller that has real file paths -- ``workflows.compare_classify``, the
    one classification every scalar ``compare`` route runs) rather than any
    ELF-level identity (build-id, soname, symbol-table digest): the sha256
    is the only signal available that is unconditionally exact regardless
    of binary format (ELF/PE/Mach-O) or whether the snapshot carries ELF
    metadata at all, and it needs no new model field or extraction work.

    *old_snapshot_digest*/*new_snapshot_digest* are the fallback signal for
    a run with no live binary at all -- a snapshot-input comparison
    (``--old-snapshot``/``--new-snapshot``) never populates
    ``old_metadata``/``new_metadata`` (``collect_metadata`` deliberately
    returns ``None`` for a JSON/text snapshot path -- its own docstring:
    "not a binary, so a same-binary comparison must never claim it"), so
    without this fallback the guard could never fire on that pattern even
    when the two snapshots are content-identical. A caller with real
    ``AbiSnapshot`` objects in scope (``workflows.compare_classify``) passes a canonical content digest of each
    (e.g. a sha256 of ``serialization.snapshot_to_json``); this function
    only ever compares the two strings it is given -- it never computes one
    itself, keeping this module's own "depends only on the snapshot model
    and the policy enums" dependency-direction invariant (module docstring)
    intact. Consulted only when ``old_metadata``/``new_metadata`` did not
    already resolve an answer, so a run with a real binary on either side
    keeps the stronger, binary-level claim.

    A no-op whenever neither signal (metadata sha256, snapshot digest) is
    available on both sides, or the two available digests differ -- the
    "weaker evidence narrows conclusions" rule (root ``AGENTS.md``): a run
    genuinely built from two hand-loaded snapshots with no provenance at
    all (a pure two-snapshot Python-API comparison, per the caller not
    supplying a digest) still gets no claim either way.

    Idempotent and additive: appends to the existing
    ``DiffResult.coverage_warnings`` list already surfaced by every
    report format (JSON/SARIF/text/HTML/Markdown), so this needed no new
    field on the ADR-061 no-growth-baselined ``DiffResult``/``checker.py``.
    """
    old_meta, new_meta = result.old_metadata, result.new_metadata
    old_sha = old_meta.sha256 if old_meta is not None else old_binary_sha256
    new_sha = new_meta.sha256 if new_meta is not None else new_binary_sha256
    if old_meta is not None and new_meta is not None and old_sha != new_sha:
        return
    if old_sha and old_sha == new_sha:
        digest_prefix = old_sha[:12]
        # The two *binaries* being byte-identical says nothing about whether
        # a real change could still be caught: a comparison that also
        # analyzed header/AST evidence (e.g. --old-header/--new-header,
        # --build-info, or --sources pointing at genuinely different content
        # than what produced this identical .so/.dll/.dylib) can still
        # detect a real API/source-level difference even though the binary
        # content is the same -- so the stronger "this comparison cannot
        # detect a change" claim is only true when no such evidence was in
        # play (Codex review, fresh evidence: the original wording
        # overclaimed for exactly this case).
        # Also true whenever the comparison already produced a real
        # finding: L3-L5 build/source-pack evidence can detect and report a
        # change without ever setting "header" in evidence_tiers (that list
        # only reflects snapshot-level elf/dwarf/header/pe/macho facts), so
        # a non-empty result.changes directly contradicts "cannot detect a
        # change" regardless of which tier produced it (Codex review, fresh
        # evidence).
        if "header" in result.evidence_tiers or bool(result.changes):
            detection_note = (
                "any ABI/API difference this run could still catch would "
                "have to come from the header/build evidence supplied "
                "alongside these binaries, not from the binaries themselves"
            )
        else:
            detection_note = (
                "this comparison cannot detect a change even if one was "
                "intended -- verify the correct build artifacts were provided"
            )
        result.coverage_warnings.append(
            f"old and new binaries are {SAME_BINARY_WARNING_MARKER} "
            f"(sha256 {digest_prefix}...); {detection_note}"
        )
    elif old_snapshot_digest is not None and new_snapshot_digest is not None:
        if old_snapshot_digest != new_snapshot_digest:
            return
        # A snapshot-content match is a claim about the *canonical
        # serialization* (every fact the snapshot captures -- header/build
        # facts included, since those are already fields on the snapshot
        # object being serialized), not about the original snapshot files'
        # raw bytes, and not about any underlying binary at all -- neither
        # exists to be identical here. So this branch deliberately doesn't
        # share the binaries-only wording above (Codex review, fresh
        # evidence): "header evidence supplied alongside these binaries"
        # would both invent binaries that don't exist and imply separate,
        # un-hashed header evidence that could still differ -- when in
        # fact any header/build facts are already part of what matched.
        # Only evidence entirely outside the snapshot's own captured
        # fields (reflected by a non-empty result.changes -- a real
        # finding already surfaced from such evidence) leaves room for a
        # detectable difference.
        if bool(result.changes):
            detection_note = (
                "any ABI/API difference this run could still catch would "
                "have to come from evidence outside these snapshots' own "
                "captured facts, not from the snapshot content itself"
            )
        else:
            detection_note = (
                "this comparison cannot detect a change even if one was "
                "intended -- verify the correct snapshot files were provided"
            )
        result.coverage_warnings.append(
            f"old and new abi snapshots' evidence is "
            f"{SAME_BINARY_WARNING_MARKER} (digest "
            f"{old_snapshot_digest.removeprefix('sha256:')[:12]}...); "
            f"{detection_note}"
        )
