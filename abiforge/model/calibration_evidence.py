# SPDX-License-Identifier: Apache-2.0
"""Per-side header availability for the stripped Linux release pilots."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from abiforge.model.config import BINARY, HEADERS_STRIPPED, EvidenceSet

ScanStatus = Literal["complete", "partial", "failed"]


@dataclass(frozen=True)
class EvidenceProfile:
    """Requested inputs and scan outcomes, independent of the checker verdict.

    A complete binary-only scan intentionally omits headers. A failed or
    partial header scan invalidates the requested comparison even if the
    other side uses only a binary.
    """

    old: EvidenceSet
    new: EvidenceSet
    old_status: ScanStatus = "complete"
    new_status: ScanStatus = "complete"

    def __post_init__(self) -> None:
        for inputs, status in (
            (self.old, self.old_status),
            (self.new, self.new_status),
        ):
            if inputs not in (BINARY, HEADERS_STRIPPED):
                raise ValueError("release pilots require B or B+H on each side")
            if status not in ("complete", "partial", "failed"):
                raise ValueError(f"unknown scan status: {status}")
            if status != "complete" and "H" not in inputs:
                raise ValueError(
                    "cannot report a header scan failure without requesting headers"
                )

    @property
    def effective(self) -> EvidenceSet | None:
        """Evidence supporting two-sided claims, or None for an invalid scan."""
        if self.old_status != "complete" or self.new_status != "complete":
            return None
        return EvidenceSet(self.old.atoms & self.new.atoms)

    def receipt(self) -> dict[str, object]:
        def side(inputs: EvidenceSet, status: ScanStatus) -> dict[str, object]:
            return {
                "requested": sorted(inputs.atoms),
                "headers": status if "H" in inputs else "absent",
            }

        common = self.effective
        return {
            "old": side(self.old, self.old_status),
            "new": side(self.new, self.new_status),
            "effective": sorted(common.atoms) if common is not None else None,
        }


PROFILES = {
    "L2": EvidenceProfile(HEADERS_STRIPPED, HEADERS_STRIPPED),
    "L0": EvidenceProfile(BINARY, BINARY),
    "L2-L0": EvidenceProfile(HEADERS_STRIPPED, BINARY),
    "L0-L2": EvidenceProfile(BINARY, HEADERS_STRIPPED),
}
