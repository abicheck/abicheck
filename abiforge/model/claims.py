# SPDX-License-Identifier: Apache-2.0
"""Typed observations and compatibility claims, the shared evidence vocabulary.

A *fact* is one measured property of one entity (``ns::R`` / ``field.offset`` /
``b`` = 64 bits). *Evidence* is what one source established about one side. It
names the inventories it read to the end, because only a closed inventory can
turn an absent fact into a removal. A *claim* is what a checker reported. The
three never mix: nothing here reads a checker, and a claim carries no fact.

Status words map onto the terms ``abicheck.policy.assurance_scope`` already
uses (``ASSURANCE_TERMS``), so a sidecar and a record assurance read alike.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

SCHEMA = 1
#: Every verdict and decision, from the best to the worst. ``UNCONFIRMED`` (no
#: type-level evidence, ADR-090) claims no compatibility and states no break.
VERDICTS = (
    "NO_CHANGE",
    "COMPATIBLE",
    "COMPATIBLE_WITH_RISK",
    "UNCONFIRMED",
    "API_BREAK",
    "BREAKING",
)

Value = str | int | bool | tuple["Value", ...]
Side = Literal["old", "new"]
Status = Literal[
    "independently_checked",
    "contradicted",
    "insufficient_evidence",
    "unsupported",
    "conflicting_evidence",
]

#: This module's outcome -> ``policy.assurance_scope.Status``.
ASSURANCE_TERMS: dict[Status, str] = {
    "independently_checked": "verified",
    "contradicted": "conflict",
    "conflicting_evidence": "conflict",
    "insufficient_evidence": "unknown",
    "unsupported": "unknown",
}


@dataclass(frozen=True)
class Profile:
    """The target one observation is about. Two profiles compare by equality."""

    machine: str
    pointer_bits: int
    cxx_abi: str = "itanium"

    def __post_init__(self) -> None:
        if not self.machine or self.pointer_bits not in (32, 64):
            raise ValueError("incomplete target profile")


def leaf_name(symbol: str) -> str:
    """The source name of an object: itself in C, the last name in ``_ZN1n1vE``."""
    leaf, rest = symbol, symbol[2:].lstrip("NKL") if symbol[:2] == "_Z" else ""
    while size := re.match(r"\d+", rest):
        end = size.end() + int(size[0])
        leaf, rest = rest[size.end() : end], rest[end:]
    return leaf


@dataclass(frozen=True, order=True)
class Key:
    """Which property of which entity: the join key between sources and sides."""

    entity: str
    aspect: str
    slot: str = ""

    def __post_init__(self) -> None:
        if not self.entity or not self.aspect:
            raise ValueError("a fact needs an entity and an aspect")


@dataclass(frozen=True)
class Evidence:
    """What one source measured on one side."""

    side: Side
    source: str
    profile: Profile
    facts: Mapping[Key, Value]
    #: Aspects this source enumerated completely for every entity it reports,
    #: and (as ``*aspect``) aspects it enumerated over the whole artifact.
    closed: frozenset[str] = frozenset()

    @staticmethod
    def collect(rows: Iterable[tuple[Key, Value]]) -> dict[Key, Value]:
        """Reject a second, different or equal, value for one key.

        A source that states a property twice has merged two entities or read
        one twice. Neither may be resolved by keeping the last value.
        """
        out: dict[Key, Value] = {}
        for key, value in rows:
            if key in out:
                raise ValueError(f"duplicate observation: {key}")
            out[key] = value
        return out


@dataclass(frozen=True)
class Claim:
    """One finding, as a report states it."""

    kind: str
    entity: str
    slot: str = ""
    old: str | None = None
    new: str | None = None
    decision: str | None = None
    claim_id: str = ""
    #: Functions the finding says its change reaches. Only JSON carries them,
    #: so two formats of one finding still compare equal.
    affected: tuple[str, ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class Check:
    """The verifier's answer about one claim."""

    claim: Claim
    status: Status
    reason: str
    entity: str = ""
    rule: str = ""
    old: Value | None = None
    new: Value | None = None
    evidence: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    unverified: tuple[str, ...] = ()

    @property
    def assurance(self) -> str:
        return ASSURANCE_TERMS[self.status]


@dataclass(frozen=True)
class Omission:
    """A measured change no reported claim accounts for."""

    rule: str
    key: Key
    old: Value | None
    new: Value | None
    accepted_kinds: tuple[str, ...]


@dataclass(frozen=True)
class Verification:
    """The whole projection: every claim answered, every measured change matched.

    ``agrees`` needs evidence. A run that measured nothing, or only things no
    rule covers, does not agree. ``preserved`` lists properties measured equal
    on both sides, the only basis on which this layer states preservation.
    """

    checks: tuple[Check, ...]
    omissions: tuple[Omission, ...]
    preserved: tuple[Key, ...]
    conflicts: tuple[Key, ...]
    #: Properties measured with two different values, whatever the report says.
    differences: tuple[Key, ...] = ()
    gaps: tuple[str, ...] = ()
    profile: Profile | None = None
    schema: int = field(default=SCHEMA)

    @property
    def agrees(self) -> bool:
        return (
            self.profile is not None
            and (
                bool(self.preserved)
                or any(c.status == "independently_checked" for c in self.checks)
            )
            and not self.omissions
            and not self.conflicts
            and not any(
                c.status in ("contradicted", "conflicting_evidence")
                for c in self.checks
            )
        )

    def understated(self, verdict: str) -> Check | None:
        """A checked finding whose own decision is worse than *verdict*."""
        for check in self.checks:
            said = check.claim.decision
            if (
                check.status == "independently_checked"
                and said is not None
                and VERDICTS.index(said) > VERDICTS.index(verdict)
            ):
                return check
        return None

    def counts(self) -> dict[str, int]:
        out = dict.fromkeys(ASSURANCE_TERMS, 0)
        for check in self.checks:
            out[check.status] += 1
        return {
            **out,
            "omitted": len(self.omissions),
            "preserved": len(self.preserved),
            "differences": len(self.differences),
            "conflicts": len(self.conflicts),
        }

    def to_dict(self) -> dict[str, Any]:
        """The versioned sidecar. ``assurance`` uses the product's own terms."""
        return {
            "schema": self.schema,
            "agrees": self.agrees,
            "profile": asdict(self.profile) if self.profile else None,
            "counts": self.counts(),
            "claims": [
                {
                    "claim_id": c.claim.claim_id,
                    "kind": c.claim.kind,
                    "entity": c.entity or c.claim.entity,
                    "slot": c.claim.slot,
                    "decision": c.claim.decision,
                    "reported": {"old": c.claim.old, "new": c.claim.new},
                    "measured": {"old": c.old, "new": c.new},
                    "rule": c.rule,
                    "assurance": {
                        "status": c.status,
                        "term": c.assurance,
                        "reason": c.reason,
                        "evidence": list(c.evidence),
                        "assumptions": list(c.assumptions),
                        "unverified": list(c.unverified),
                    },
                }
                for c in self.checks
            ],
            "omissions": [asdict(o) for o in self.omissions],
            "conflicts": [asdict(k) for k in self.conflicts],
            "preserved": [asdict(k) for k in self.preserved],
            "differences": [asdict(k) for k in self.differences],
            "gaps": list(self.gaps),
        }
