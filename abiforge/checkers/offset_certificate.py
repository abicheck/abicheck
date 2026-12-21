# SPDX-License-Identifier: Apache-2.0
"""Project the default CLI report into the independent field-offset checker."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from abicheck.policy.offset_certificate import (
    LayoutEvidence,
    OffsetClaim,
    verify_offsets,
)


def certify(
    report: dict[str, Any],
    record: str,
    target: str,
    exposed: bool,
    expected: list[dict[str, int]],
    observed: list[dict[str, int]],
) -> dict[str, Any]:
    def layout(values: dict[str, int]) -> LayoutEvidence:
        return LayoutEvidence(record, target, exposed, tuple(sorted(values.items())))

    claims = []
    for row in report["changes"]:
        if row["kind"] != "type_field_offset_changed":
            continue
        if row["severity"] != "breaking" or row["contract_relevance"] != "IN_CONTRACT":
            raise ValueError(
                "offset severity or relevance disagrees with the public default"
            )
        claims.append(
            OffsetClaim(
                row["symbol"],
                row["field_name"],
                row["old_value"],
                row["new_value"],
                row["compatibility_decision"],
            )
        )
    result = verify_offsets(
        layout(expected[0]),
        layout(expected[1]),
        layout(observed[0]),
        layout(observed[1]),
        tuple(claims),
    )
    return {"claims": [asdict(c) for c in claims], **asdict(result)}
