# SPDX-License-Identifier: Apache-2.0
"""Independent check of a plain-record offset claim under the default policy.

The caller supplies two ordered, independently obtained layouts per side.
A verified claim is conditional on field identity, exposure and the target
profile. It says nothing about other rules or the overall release verdict.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class LayoutEvidence:
    record: str
    target: str
    exposed: bool | None
    fields: tuple[tuple[str, int | None], ...]
    unit: str = "bits"


@dataclass(frozen=True)
class OffsetClaim:
    record: str
    field: str
    old_bits: str
    new_bits: str
    decision: str
    rule: str = "type_field_offset_changed"
    unit: str = "bits"
    version: int = 1


@dataclass(frozen=True)
class Check:
    status: Literal["verified", "no_offset_change", "opaque", "unknown", "rejected"]
    reason: str


def verify_offsets(
    old: LayoutEvidence,
    new: LayoutEvidence,
    observed_old: LayoutEvidence,
    observed_new: LayoutEvidence,
    claims: tuple[OffsetClaim, ...],
) -> Check:
    """Check the complete offset projection, including multiplicity.

    The scope is ordinary, uniquely named, disjoint, byte-aligned fields.
    Unknown evidence cannot establish even an empty projection. Opaque
    records can only justify withholding a public offset claim.
    """
    for layout in (old, new, observed_old, observed_new):
        if not layout.target or not layout.record or layout.exposed is None:
            return Check("unknown", "missing identity, target or exposure")
        if layout.unit != "bits" or type(layout.exposed) is not bool:
            return Check("rejected", "invalid unit or exposure")
        names = set()
        offsets = set()
        for name, bits in layout.fields:
            if bits is None:
                return Check("unknown", "missing offset")
            if (
                not name
                or name in names
                or type(bits) is not int
                or bits < 0
                or bits % 8
                or bits in offsets
            ):
                return Check("rejected", "invalid or ambiguous plain record")
            names.add(name)
            offsets.add(bits)
    if old != observed_old or new != observed_new:
        return Check("rejected", "layout sources disagree")
    if (
        old.record != new.record
        or old.target != new.target
        or old.exposed != new.exposed
    ):
        return Check("unknown", "incomparable record, target or visibility")
    if not old.exposed:
        if claims:
            return Check("rejected", "opaque record has a public offset claim")
        return Check("opaque", "no direct public reads in this model")
    before, after = dict(old.fields), dict(new.fields)
    shared = before.keys() & after.keys()
    if not shared:
        return Check("unknown", "no matched fields")
    moved = {key for key in shared if before[key] != after[key]}
    for claim in claims:
        if type(claim.version) is not int or claim.version != 1 or claim.unit != "bits":
            return Check("rejected", "unsupported certificate version or unit")
        if (
            claim.rule != "type_field_offset_changed"
            or claim.record != old.record
            or claim.field not in moved
        ):
            return Check("rejected", "unexpected or duplicate offset claim")
        if (claim.old_bits, claim.new_bits) != (
            str(before[claim.field]),
            str(after[claim.field]),
        ):
            return Check("rejected", "incorrect directed offsets")
        if claim.decision != "BREAKING":
            return Check("rejected", "unexpected default decision")
        moved.remove(claim.field)
    if moved:
        return Check("rejected", "missing offset claim")
    if not claims:
        return Check("no_offset_change", "matched field starts unchanged")
    return Check("verified", "an admissible old reader can observe a stale offset")
