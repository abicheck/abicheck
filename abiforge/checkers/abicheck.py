"""The abicheck adapter: the only abiforge module that imports abicheck.

abiforge's core (the space model, the edit operators, their declared ground
truth, the compiler/execution oracle and the coverage accounting) is written
from the C/C++ language and platform ABI rules, not from any checker. A
checker under test plugs in through an adapter in ``checkers/``. Three seams
keep the rest of abiforge free of abicheck's types:

* ``protocol.Checker`` -- ``judge(old, new) -> Judgement``: the verdict, finding
  kinds and entity-attributed findings for an old/new pair. The harness and the
  run modules depend on this seam only; ``CHECKER`` here implements it;
* ``kind_catalog`` -- the taxonomy facts (default verdicts, ``observable_at``,
  binary-gated kinds, the finding vocabulary) that ``model/`` and ``operators/``
  read;
* ``snapshot``, ``header_backend_problem`` and the diagnostics (``answer``,
  ``function_findings``, ``debug_evidence``) -- building a snapshot, probing a
  backend, and explaining a failing cell.

The operators' expectations are spelled in abicheck's ``ChangeKind``
vocabulary today; a second checker needs a translation of that vocabulary
(see ``abiforge/README.md`` "Checking other tools").

``tests/test_abiforge_boundaries.py`` fails when any other abiforge module
imports abicheck, or when abiforge imports ``tests`` or ``pytest``.
"""

from __future__ import annotations

import os
import subprocess
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from abiforge.checkers.protocol import Judgement, SurfaceDiagnostic, SurfaceResidual
from abiforge.model.finding import Finding

if TYPE_CHECKING:
    from abicheck.buildsource.source_abi import SourceAbiSurface
    from abicheck.checker_types import DiffResult
    from abicheck.model.change import Change
    from abicheck.model.snapshot import AbiSnapshot as AbiSnapshot

#: The verdict an adapter returns when the checker refuses to compare.
REFUSED = "REFUSED"

#: Run the checker's full public dump workflow instead of its library entry
#: point (record-layout enrichment included).
PUBLIC_DUMP_ENV = "ABICHECK_EDIT_CORPUS_PUBLIC_DUMP"


def snapshot(
    so: Path,
    headers: Sequence[Path],
    *,
    version: str,
    is_cxx: bool,
    backend: str,
    gcc_options: str | None,
    compiler: str | None = None,
    build_info: Path | None = None,
    sources: Path | None = None,
    follow_deps: bool = False,
    include_roots: Sequence[Path] = (),
    frontend_context: str = "host",
    public_dump: bool = False,
) -> AbiSnapshot:
    """abicheck's snapshot of one built library, made the way users get it.

    *build_info* is the build's ``compile_commands.json`` (L3 build data).
    Such a snapshot is made by the typed dump workflow ``abicheck dump -H
    --build-info`` runs, which also parses the headers in the build's own
    compile context and embeds the build facts. *sources* is the build's
    source tree (L4/L5): the same typed workflow ``abicheck dump -H
    --sources`` runs, which embeds the source facts. *follow_deps* resolves
    the library's DT_NEEDED closure as ``abicheck dump --follow-deps`` does,
    searching the library's own directory (where the harness puts it).
    *include_roots* are given as ``abicheck dump -I`` gives them: include
    search roots that the public set may own (``Seed.include_root``).
    *frontend_context* selects the DPC++ host or device header parse.
    *public_dump* uses the full native dump workflow for a binary and its
    headers, including record-layout enrichment.
    """
    snap = _snapshot(
        so,
        headers,
        version,
        is_cxx,
        backend,
        gcc_options,
        build_info,
        sources,
        compiler=compiler,
        include_roots=list(include_roots),
        frontend_context=frontend_context,
        public_dump=public_dump,
    )
    if snap.sycl is None:
        # The public dump attaches the SYCL runtime inventory around the
        # library (``try_attach_sycl_metadata``); the in-process ``dump``
        # shortcut below does not, so attach it here the same way.
        from abicheck.extract.metadata_attach import try_attach_sycl_metadata

        try_attach_sycl_metadata(snap, so)
    if follow_deps:
        from abicheck.dependency_info import populate_dependency_info

        populate_dependency_info(snap, so, [so.parent], None, "")
    return snap


def round_trip_snapshot(snap: AbiSnapshot, path: Path) -> AbiSnapshot:
    """Save and reopen a snapshot through abicheck's public persistence API."""
    from abicheck.serialization import load_snapshot, save_snapshot

    save_snapshot(snap, path)
    return load_snapshot(path)


def has_resolved_source_alias(surface: SourceAbiSurface, name: str) -> bool:
    from abicheck.buildsource.source_abi import RECORD_ALIAS_TARGET

    return any(
        entity.qualified_name == name and entity.relations.get(RECORD_ALIAS_TARGET)
        for entity in surface.reachable_types
    )


def source_finding_kinds(
    old: SourceAbiSurface, new: SourceAbiSurface, symbol: str
) -> set[str]:
    from abicheck.buildsource.source_diff import diff_source_abi

    return {
        change.kind.value.upper()
        for change in diff_source_abi(old, new)
        if change.symbol == symbol
    }


def snapshot_input_digest(snap: AbiSnapshot) -> str:
    """Fingerprint every field of the public snapshot document for a replay audit."""
    from abicheck.storage.snapshot_encode import snapshot_content_digest

    return snapshot_content_digest(snap)


def try_profile_snapshot(
    *args: Any, **kwargs: Any
) -> tuple[AbiSnapshot | None, str | None]:
    """Retain a producer observation when the selected frontend rejects its flags."""
    from abicheck.errors import AbicheckError

    try:
        return snapshot(*args, **kwargs), None
    except AbicheckError as exc:
        return None, str(exc)


def _snapshot(
    so: Path,
    headers: Sequence[Path],
    version: str,
    is_cxx: bool,
    backend: str,
    gcc_options: str | None,
    build_info: Path | None,
    sources: Path | None,
    *,
    compiler: str | None,
    include_roots: list[Path],
    frontend_context: str,
    public_dump: bool,
) -> AbiSnapshot:
    from abicheck.compile_context import CompileContext
    from abicheck.dumper import dump

    headers = list(headers)
    lang = "c++" if is_cxx else "c"
    compile_context = CompileContext(
        gcc_path=compiler,
        gcc_options=gcc_options if headers else None,
        frontend=backend,
        frontend_context=frontend_context,
    )
    if build_info is not None or sources is not None:
        from abicheck.workflows.dump.request import run_dump_request
        from abicheck.workflows.request_inputs import InputSpec
        from abicheck.workflows.service_requests import DumpRequest

        return run_dump_request(
            DumpRequest(
                input=InputSpec(
                    path=so,
                    headers=tuple(headers),
                    version=version,
                    build_info=build_info,
                    sources=sources,
                    compile=compile_context,
                ),
                lang=lang,
                frontend=backend,
            )
        )
    if public_dump or os.environ.get(PUBLIC_DUMP_ENV):
        # Scope dependency declarations only after their public roots are
        # known. A header may reference a type through a declaration whose
        # linker spelling the binary no longer exports (e.g. a dual ABI flip).
        # Stamping provenance after run_dump cannot restore a pruned type.
        from abicheck.header_utils import split_public_header_inputs
        from abicheck.workflows.dump.native import run_dump

        files, dirs = split_public_header_inputs(headers)
        return run_dump(
            so,
            "elf",
            headers,
            includes=include_roots or None,
            version=version,
            lang=lang,
            lang_explicit=True,
            frontend=backend,
            compile=compile_context,
            public_headers=files or None,
            public_header_dirs=dirs or None,
            public_include_search_dirs=include_roots or None,
        )
    snap = dump(
        so,
        headers,
        version=version,
        compiler="c++" if is_cxx else "cc",
        gcc_path=compiler,
        lang=lang,
        header_backend=backend,
        gcc_options=gcc_options if headers else None,
        frontend_context=frontend_context,
        # ``abicheck dump -H`` tags each header it is given public
        # (ADR-015 provenance); the bare ``dump()`` only does when told,
        # and without it the cross-source checks (public-not-exported,
        # exported-not-public) never run.
        public_headers=headers or None,
        extra_includes=include_roots or None,
        public_include_search_dirs=include_roots or None,
    )
    if headers and backend == "clang":
        # The public dump workflow (``abicheck dump``/``compare``) enriches
        # a clang-backend snapshot with record layout after ``dump()``; the
        # bare ``dumper.dump()`` does not (known-gaps "`dumper.dump()` never
        # runs the clang record-layout pass"). Mirror the workflow, so the
        # corpus judges what users get.
        from abicheck.extract.headers.clang.layout_tool import (
            attach_clang_layout,
        )

        snap = attach_clang_layout(
            snap,
            headers,
            include_roots,
            lang=lang,
            compile=compile_context,
        )
    if headers:
        # ``abicheck dump -H`` takes the headers it parses as the library's
        # public-header set and classifies every declaration's origin against
        # it (``finish_provenance``); the bare ``dumper.dump()`` leaves origin
        # unknown, so a declared-but-unexported entry has no public-contract
        # fact and its gained export reads as a plain addition. Mirror it.
        from abicheck.workflows.snapshot_factory import finish_provenance

        snap = finish_provenance(
            snap,
            headers,
            None,
            include_search_dirs=include_roots or None,
        )
    return snap


def _projected(old: AbiSnapshot, new: AbiSnapshot) -> tuple[AbiSnapshot, AbiSnapshot]:
    """Both operands at the evidence rung both reach, as ``abicheck compare`` does."""
    from abicheck.policy.common_evidence_depth import common_evidence_depth
    from abicheck.policy.depth_projection import project_pair_to_depth

    return project_pair_to_depth(old, new, common_evidence_depth(old, new))


def _judge(
    old: AbiSnapshot,
    new: AbiSnapshot,
    contract: str | None = None,
    *,
    mixed: list[Change] | None = None,
) -> DiffResult:
    """abicheck's own result for projected operands; raises ``AbicheckError`` on
    refusal, which the callers decide on. *contract* (``public``) judges as
    ``abicheck compare --contract <contract>`` does."""
    from abicheck.checker import compare

    # ``abicheck compare`` always runs the pattern-verdict pass (ADR-068
    # made it unconditional on the CLI); the bare ``checker.compare()``
    # keeps it opt-in so a direct caller can score raw detector output.
    # Mirror the CLI: without it, HANDLE_TYPE_CHANGED,
    # OPAQUE_INVARIANT_BROKEN and every newly-introduced anti-pattern
    # finding can never be reported, whatever the snapshots say.
    extra = _build_data_changes(old, new)
    if mixed:
        extra = [*(extra or ()), *mixed]
    if contract is not None:
        # ``--contract`` runs through the CLI's own chokepoint, which resolves
        # each side's public surface and evaluates the contract.
        from abicheck.workflows.compare_policy import compare_snapshots

        return compare_snapshots(
            old, new, extra_changes=extra or None, contract_mode=contract
        )
    if extra is None:
        return compare(old, new, pattern_verdicts=True)
    # A pair carrying L3-L5 evidence is compared through the
    # ``abicheck compare`` chokepoint itself (``compare_snapshots``:
    # surface metrics, build-context reconciliation and each side's
    # resolved public surface on top of the pattern verdicts), so the
    # evidence variants judge exactly what the CLI reports.
    from abicheck.workflows.compare_policy import compare_snapshots

    return compare_snapshots(old, new, extra_changes=extra)


def _judge_pair(
    old: AbiSnapshot,
    new: AbiSnapshot,
    contract: str | None = None,
    *,
    surface_diagnostic: SurfaceDiagnostic | None = None,
) -> Judgement:
    """abicheck's judgement of an old/new pair: its verdict, the kinds it reports,
    the kinds whose ADR-084 downgrade is disclosed, and each finding with the
    entity it is attributed to.

    A refusal (``AbicheckError``, e.g. a profile mismatch) is abicheck's answer:
    ``REFUSED`` plus the error type, with nothing disclosed and no findings.
    """
    from abicheck.compare.debug_declarations import DEBUG_DECLARATION_RULE
    from abicheck.compare.value_parameter_convention import asymmetric_parameter_changes
    from abicheck.errors import AbicheckError
    from abicheck.policy.binary_gate_marker import BINARY_GATE_RULE_ID

    mixed = asymmetric_parameter_changes(old, new)
    old, new = _projected(old, new)
    try:
        result = _judge(old, new, contract, mixed=mixed)
    except AbicheckError as exc:
        return Judgement(REFUSED, frozenset({type(exc).__name__}), frozenset(), ())
    kinds = frozenset(ch.kind.name for ch in result.changes)
    disclosed = frozenset(
        ch.kind.name
        for ch in result.changes
        if ch.modulation_rule in (BINARY_GATE_RULE_ID, DEBUG_DECLARATION_RULE)
    )
    return Judgement(
        result.verdict.name,
        kinds,
        disclosed,
        _findings(result, contract is not None),
        _unresolved_exports(result),
        (
            _surface_residual(old, new, result, surface_diagnostic)
            if surface_diagnostic is not None
            else None
        ),
    )


def _surface_residual(
    old: AbiSnapshot,
    new: AbiSnapshot,
    result: DiffResult,
    diagnostic: SurfaceDiagnostic,
) -> SurfaceResidual:
    from abicheck.storage.snapshot_encode import sectioned_document_for_write
    from abicheck.workflows.surface_residual import classify_surface_residual

    try:
        coverage = classify_surface_residual(
            old,
            new,
            sectioned_document_for_write(old),
            sectioned_document_for_write(new),
            result.changes,
        )
    except Exception as exc:
        # A diagnostic failure must not replace the checker's judgement.
        return {"error": f"{type(exc).__name__}: {exc}"}
    reasons = Counter(c.scope_reason for c in coverage if c.scope_reason is not None)
    explained = sum(c.explained for c in coverage)
    out_of_scope = sum(reasons.values())
    return {
        "differences": len(coverage),
        "explained": explained,
        "out_of_scope": out_of_scope,
        "unexplained": len(coverage) - explained - out_of_scope,
        "out_of_scope_by_reason": dict(reasons),
        "details": [
            {
                "entity": list(c.difference.entity),
                "field": c.difference.field_path,
                "kind": c.difference.kind,
                "rule": c.rule,
                "scope_reason": c.scope_reason,
            }
            for c in coverage
            if diagnostic == "no-op" or (not c.explained and not c.out_of_scope)
        ],
    }


def _unresolved_exports(result: DiffResult) -> int | None:
    """The larger side's count of exports its contract could not place
    (the report's ``export_resolution``), or None when neither side has one."""
    sides = (result.export_resolution or {}).values()
    counts = [int(side["unresolved"]) for side in sides if side]
    return max(counts) if counts else None


class AbicheckChecker:
    """The abicheck adapter, as abiforge's ``Checker`` protocol."""

    def judge(
        self, old: AbiSnapshot, new: AbiSnapshot, *, contract: str | None = None
    ) -> Judgement:
        return _judge_pair(old, new, contract)

    def judge_with_surface(
        self,
        old: AbiSnapshot,
        new: AbiSnapshot,
        diagnostic: SurfaceDiagnostic,
        *,
        contract: str | None = None,
    ) -> Judgement:
        return _judge_pair(old, new, contract, surface_diagnostic=diagnostic)


#: The one abicheck adapter instance the harness and the run modules judge with.
CHECKER = AbicheckChecker()


def _findings(result: DiffResult, contract: bool = False) -> tuple[Finding, ...]:
    """Each reported change as a structured ``Finding``: kind, the entity it is
    attributed to (the change's symbol and resolved qualified name) and the
    verdict category it contributes, read from the typed result; judged
    under a contract (*contract*), also its contract relevance."""
    from abicheck.checker_policy import (
        API_BREAK_KINDS,
        BREAKING_KINDS,
        COMPATIBLE_KINDS,
        RISK_KINDS,
    )
    from abicheck.policy.classification import effective_category

    sets = (
        frozenset(BREAKING_KINDS),
        frozenset(API_BREAK_KINDS),
        frozenset(COMPATIBLE_KINDS),
        frozenset(RISK_KINDS),
    )
    return tuple(
        Finding(
            kind=ch.kind.name,
            symbol=ch.symbol,
            qualified_name=ch.qualified_name,
            impact=effective_category(ch, *sets).name,
            field_name=ch.field_name,
            old_value=None if ch.old_value is None else str(ch.old_value),
            new_value=None if ch.new_value is None else str(ch.new_value),
            affected_symbols=tuple(ch.affected_symbols or ()),
            contract_relevance=_relevance(ch) if contract else None,
            text=ch.description or "",
        )
        for ch in result.changes
    )


def _relevance(change: Change) -> str | None:
    relevance = getattr(change, "contract_relevance", None)
    return None if relevance is None else str(getattr(relevance, "value", relevance))


def answer(old: AbiSnapshot, new: AbiSnapshot) -> tuple[str, frozenset[str]]:
    """(verdict name, ChangeKind names); ``REFUSED`` plus the error type on refusal.

    A refusal (``abicheck.errors.AbicheckError``, e.g. a profile mismatch) is
    abicheck's answer, not a harness failure: it is neither clean nor a break.
    """
    judgement = CHECKER.judge(old, new)
    return judgement.verdict, judgement.kinds


def debug_evidence(snap: AbiSnapshot) -> str:
    """What debug-info evidence the snapshot recorded, per channel.

    A diagnostic for a failing cell: a DWARF-derived kind can only appear if
    the snapshot carries the layout channel it reads.
    """
    from abicheck.model.debug_evidence import debug_info_evidence

    ev = debug_info_evidence(snap)
    return f"basic={ev.basic} advanced={ev.advanced} layout_content={ev.layout_content}"


def function_findings(old: AbiSnapshot, new: AbiSnapshot) -> tuple[str, ...]:
    """Each function-level finding (``FUNC_*``) as ``KIND symbol (qualified name)``.

    A diagnostic for a failing cell only: it names the exact symbols abicheck
    emitted, so a renamed thunk shows up as its removal plus its addition.
    """
    from abicheck.errors import AbicheckError

    old, new = _projected(old, new)
    try:
        result = _judge(old, new)
    except AbicheckError:
        return ()
    return tuple(
        f"{c.kind.name} {c.symbol} ({c.qualified_name or c.description})"
        for c in result.changes
        if c.kind.name.startswith("FUNC_")
    )


def _build_data_changes(old: AbiSnapshot, new: AbiSnapshot) -> list[Change] | None:
    """The L3-L5 findings ``abicheck compare`` folds in from embedded evidence.

    Only a pair carrying embedded build or source data
    (``snapshot(build_info=..., sources=...)``)
    takes this step, so every other cell is compared as before.
    """
    from abicheck.buildsource.evidence_report import prepare_embedded_build_source
    from abicheck.evidence_depth import embedded_header_graph

    if not any(
        s.build_source is not None or embedded_header_graph(s) is not None
        for s in (old, new)
    ):
        return None

    extra, _rows, _metrics, _ev = prepare_embedded_build_source(
        old, new, "build", None, None, None, None, None
    )
    return list(extra or ())


def header_backend_problem(backend: str, driver: str, lang: str) -> str | None:
    """Why abicheck's *backend* header backend cannot run on this host, or None.

    Only the native gcc plugin needs a probe here (it must be built for the
    installed gcc); the other backends are checked by the caller.
    """
    if backend != "gcc":
        return None
    from abicheck.errors import SnapshotError
    from abicheck.extract.headers.gcc.discovery import find_plugin

    try:
        find_plugin(driver, lang)
    except (SnapshotError, OSError, subprocess.SubprocessError) as exc:
        return f"gcc header backend: {str(exc).splitlines()[0]}"
    return None


def verify_release_evidence(snap: AbiSnapshot, expected_ast: str | None) -> None:
    """Reject a degraded L2 scan or unexpected debug enrichment in a release pilot."""
    from abicheck.model.debug_evidence import (
        NO_DEBUG_INFO_EVIDENCE,
        debug_info_evidence,
    )

    if debug_info_evidence(snap) != NO_DEBUG_INFO_EVIDENCE:
        raise ValueError(f"unexpected debug evidence: {debug_evidence(snap)}")
    if snap.ast_producer != expected_ast:
        raise ValueError(
            f"expected header producer {expected_ast}, got {snap.ast_producer}"
        )
    if excluded_release_headers(snap):
        raise ValueError("incomplete release pilot header scan")


def excluded_release_headers(snap: AbiSnapshot) -> set[str]:
    """Which requested inputs the header producer had to drop."""
    from abicheck.model.header_exclusion_record import excluded_headers_from_toolchain
    from abicheck.model.header_parse_coverage import header_parse_excluded

    return set(header_parse_excluded(snap)) | set(
        excluded_headers_from_toolchain(snap.ast_toolchain)
    )


def extraction_disclosures(snap: AbiSnapshot) -> tuple[str, ...]:
    """The facts the snapshot itself says its extraction could not establish."""
    raw = (snap.dump_provenance or {}).get("extraction_limitations", [])
    return tuple(str(r) for r in raw)
