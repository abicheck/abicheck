# SPDX-License-Identifier: Apache-2.0
"""Compare the public explicit deduction guide sets of two header snapshots."""

from __future__ import annotations

from collections import defaultdict

from ..detector_registry import registry
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.snapshot import AbiSnapshot


def _group(guides: dict[str, str]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = defaultdict(list)
    for signature, subject in sorted(guides.items()):
        grouped[subject].append(signature)
    return grouped


@registry.detector("deduction_guides")
def diff_deduction_guides(old: AbiSnapshot, new: AbiSnapshot) -> list[Change]:
    if old.cxx_deduction_guides is None or new.cxx_deduction_guides is None:
        return []
    before = _group(old.cxx_deduction_guides)
    after = _group(new.cxx_deduction_guides)
    return [
        Change(
            kind=ChangeKind.DEDUCTION_GUIDE_SET_CHANGED,
            symbol=subject,
            description=f"Public deduction guides changed for {subject}",
            old_value="; ".join(before.get(subject, [])) or None,
            new_value="; ".join(after.get(subject, [])) or None,
        )
        for subject in sorted(before.keys() | after.keys())
        if before.get(subject) != after.get(subject)
    ]
