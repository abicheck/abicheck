# SPDX-License-Identifier: Apache-2.0
"""Report aggregate specialization defaults at proven member offsets."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..diff_helpers import make_change
from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind


def default_change(
    name: str,
    old: str | None,
    new: str | None,
    scope: str | None,
    *,
    member_offset: int | None = None,
) -> Change | None:
    if old is None or new is None or old == new or len(old) != len(new):
        return None
    description = None
    location = None if scope is None else f"on {scope}"
    if member_offset is not None:
        member = f"byte offset {member_offset}"
        scope = member if scope is None else f"{scope} at {member}"
        location = f"at {member}" if location is None else f"{location} at {member}"
    if location is not None:
        description = (
            f"SYCL specialization constant {name} default changed from "
            f"0x{old} to 0x{new} {location}."
        )
    return make_change(
        ChangeKind.SYCL_SPEC_CONSTANT_DEFAULT_CHANGED,
        symbol=name,
        field_name=scope,
        old="0x" + old,
        new="0x" + new,
        description=description,
    )


def _agreed_spans(
    rows: Iterable[dict[str, Any]], name: str, value: str
) -> tuple[tuple[int, int], ...] | None:
    """Use member boundaries only when every contributing image confirms them."""
    agreed = None
    for row in rows:
        members = row.get("spec_default_members", {}).get(name)
        if not members:
            return None
        spans = []
        previous_end = 0
        for member in members:
            start = 2 * member["offset"]
            data = member["value"]
            end = start + len(data)
            if start < previous_end or end > len(value) or value[start:end] != data:
                return None
            spans.append((start, end))
            previous_end = end
        current = tuple(spans)
        if agreed is not None and current != agreed:
            return None
        agreed = current
    return agreed


def aggregate_default_changes(
    name: str,
    old: str | None,
    new: str | None,
    scope: str | None,
    old_rows: Iterable[dict[str, Any]],
    new_rows: Iterable[dict[str, Any]],
) -> list[Change]:
    if (
        old is None
        or new is None
        or (whole := default_change(name, old, new, scope)) is None
    ):
        return []
    spans = _agreed_spans(old_rows, name, old)
    if not spans or spans != _agreed_spans(new_rows, name, new):
        return [whole]
    changes = []
    previous_end = 0
    for start, end in spans:
        if old[previous_end:start] != new[previous_end:start]:
            return [whole]
        if change := default_change(
            name, old[start:end], new[start:end], scope, member_offset=start // 2
        ):
            changes.append(change)
        previous_end = end
    if old[previous_end:] != new[previous_end:]:
        return [whole]
    return changes
