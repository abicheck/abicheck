# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0

"""The evidence fold every compare route runs on a resolved snapshot pair.

Every scalar comparison route -- the typed pipeline (which the release
fan-out reaches through ``member_compare.compare_member``) and the native
``compare`` CLI -- resolves its operands and policy its own way, then
classifies through ``workflows.compare_classify``, which calls
:func:`fold_pair_evidence` and the Tier-2 ``compare_snapshots`` chokepoint.
The fold happens here once, in one order:

1. hard ELF-only removals a header-scoped pair hides (case97,
   :func:`~abicheck.l0_export_delta.fold_l0_hard_removals`);
2. build-info/source facts (ADR-028/033) diffed into ``extra_changes``;
3. the candidate-only ``--abi3-floor`` audit folded in (ADR-068 D3) -- before
   classification, so policy, suppression, the disposition ledger and the
   verdict all score it.

Resolution (inputs, suppression strictness, packs, project overrides,
probe-matrix and L0 folds) and post-processing (receipts, assurance,
exit decision) stay with each caller for now: those still differ between
routes and are recorded in ``docs/contribute/known-gaps.md``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pathlib import Path

    from ..model import AbiSnapshot
    from ..model.change import Change

__all__ = ["FoldedEvidence", "fold_pair_evidence", "load_probe_matrix_changes"]


def load_probe_matrix_changes(
    old_matrix: Path | None, new_matrix: Path | None
) -> list[Change] | None:
    """Load two build-configuration matrix snapshots and diff them (G2).

    The findings (``CXX_STANDARD_FLOOR_RAISED``, ``API_DEPENDS_ON_CONSUMER_ENV``,
    ``BEHAVIOURAL_DEFAULT_CHANGED``) need multi-configuration inputs a single
    snapshot pair does not have; they join the pair's ``extra_changes``.
    ``None`` when neither side is given. Raises ``ValidationError`` for one
    side only: a matrix diff needs both.
    """
    if old_matrix is None and new_matrix is None:
        return None
    if old_matrix is None or new_matrix is None:
        from ..errors import ValidationError
        from .service_requests import PROBE_MATRIX_ONE_SIDED

        raise ValidationError(PROBE_MATRIX_ONE_SIDED)
    from .findings import diff_matrix, load_matrix_snapshot

    return list(
        diff_matrix(load_matrix_snapshot(old_matrix), load_matrix_snapshot(new_matrix))
    )


#: Exports on both sides from which the L0 fold is worth a process of its own:
#: below it takes about as long as the fork.
_FORK_EXPORTS = 10_000


def _many_exports(old: AbiSnapshot, new: AbiSnapshot) -> bool:
    return all(
        len(getattr(getattr(side, "elf", None), "symbols", None) or ()) >= _FORK_EXPORTS
        for side in (old, new)
    )


@dataclass(frozen=True)
class FoldedEvidence:
    """:func:`fold_pair_evidence`'s result: the change set to classify, plus
    the facts callers attach or report after classification."""

    extra_changes: list[Change] | None
    layer_coverage_rows: list[dict[str, object]]
    evidence_metrics: dict[str, object]
    abi3_failure: str | None


def fold_pair_evidence(
    old: AbiSnapshot,
    new: AbiSnapshot,
    *,
    collect_mode: str,
    extra_changes: list[Change] | None,
    policy_file: Any,
    lang: str,
    contract: str | None = None,
    abi3_floor: tuple[int, int] | None,
    candidate_name: str | None = None,
    on_output: Callable[[str], None] | None = None,
    compact_evidence: bool = False,
) -> FoldedEvidence:
    """Fold a header-scoped pair's hidden ELF-only removals, diff embedded
    build/source facts into *extra_changes*, then fold the abi3 audit.

    The L0 fold runs when either snapshot is header-scoped: the header AST
    can drop a function that is still exported (a macro-gated declaration),
    and a headerless compare already sees ELF-only removals directly. It
    re-reads nothing it cannot identity-check against the snapshot.

    *extra_changes* are findings the caller already produced (probe matrix,
    L0 hard removals). *on_output* receives the build-source diff's report
    lines. A ``SnapshotError`` from the build-source step propagates
    unchanged for the caller to translate.
    """
    from ..buildsource.evidence_report import prepare_embedded_build_source
    from ..l0_export_delta import fold_l0_hard_removals
    from ..model.comparison_memo import comparison_memo_active
    from ..policy.public_surface_query import surfaces_of_pair
    from . import abi3_audit
    from .side_isolation import beside

    def l0_removals() -> list[Change] | None:
        if not (
            getattr(old, "from_headers", False) or getattr(new, "from_headers", False)
        ):
            return extra_changes
        return fold_l0_hard_removals(
            old, new, lang, extra_changes, exports_promised=contract == "exports"
        )

    # Neither step reads the other's findings, and each is a comparison of its
    # own (17 s and 20 s of an Intel SVS pair).
    large = _many_exports(old, new)
    with beside(l0_removals, worth_it=large) as l0_result:
        ev_changes, layer_coverage_rows, evidence_metrics, _ = (
            prepare_embedded_build_source(
                old,
                new,
                collect_mode,
                None,
                None,
                None,
                None,
                None,
                policy_file=policy_file,
                on_output=on_output,
                compact_evidence=compact_evidence,
            )
        )
        if large and comparison_memo_active():
            # The comparison starts with these, and the fold is not done yet.
            surfaces = surfaces_of_pair(old, new)
            surfaces.of(old), surfaces.of(new)
        extra_changes = l0_result()
    if ev_changes:
        extra_changes = [*(extra_changes or []), *ev_changes]
    extra_changes, abi3_failure = abi3_audit.fold(
        extra_changes, new, abi3_floor, candidate_name=candidate_name
    )
    return FoldedEvidence(
        extra_changes, layer_coverage_rows, evidence_metrics, abi3_failure
    )
