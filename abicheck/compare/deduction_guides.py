# SPDX-License-Identifier: Apache-2.0
"""Compare the public explicit deduction guide sets of two header snapshots."""

from __future__ import annotations

from collections import defaultdict

from ..detector_registry import registry
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.snapshot import AbiSnapshot

# Generation 142 stored signatures without explicitness or constraints.
_QUALIFIED_GUIDE_GENERATION = 143


def _group(guides: dict[str, str], *, qualified: bool) -> dict[str, list[str]]:
    grouped: dict[str, set[str]] = defaultdict(set)
    for signature, subject in guides.items():
        grouped[subject].add(signature if qualified else signature.partition("\n")[0])
    return {subject: sorted(signatures) for subject, signatures in grouped.items()}


def _same_guides(before: list[str], after: list[str]) -> bool:
    """Compare structural and written constraints at their common precision."""
    if before == after:
        return True
    structural, written = "\n  constrained ", "\n  written constraints "
    # The signature and evaluated explicitness are still comparable. The
    # structural AST key and the printed expression cannot establish an edit.
    mixed: set[str] = set()
    for left, right in ((structural, written), (written, structural)):
        mixed.update(
            {guide.partition(left)[0] for guide in before if left in guide}
            & {guide.partition(right)[0] for guide in after if right in guide}
        )

    def project(signatures: list[str]) -> list[str]:
        projected = []
        for guide in signatures:
            base = guide.partition(structural)[0].partition(written)[0]
            projected.append(
                base + "\n  constrained" if base in mixed and base != guide else guide
            )
        return sorted(projected)

    return bool(mixed) and project(before) == project(after)


@registry.detector("deduction_guides")
def diff_deduction_guides(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if old.cxx_deduction_guides is None or new.cxx_deduction_guides is None:
        return []
    qualified = all(
        snapshot.fact_generations is None
        or snapshot.fact_generations[0] >= _QUALIFIED_GUIDE_GENERATION
        for snapshot in (old, new)
    )
    before = _group(old.cxx_deduction_guides, qualified=qualified)
    after = _group(new.cxx_deduction_guides, qualified=qualified)
    return [
        Change(
            kind=ChangeKind.DEDUCTION_GUIDE_SET_CHANGED,
            symbol=subject,
            description=f"Public deduction guides changed for {subject}",
            old_value="; ".join(before.get(subject, [])) or None,
            new_value="; ".join(after.get(subject, [])) or None,
        )
        for subject in sorted(before.keys() | after.keys())
        if not _same_guides(before.get(subject, []), after.get(subject, []))
    ]
