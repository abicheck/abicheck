# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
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

"""Demote a gcc-plugin byte-aligned bit-field read across extractor generation 61
(ADR-062 D2 fallback; bug class ``storage.cross_generation_spelling_drift``).

Before generation 61 the native gcc header plugin read ``DECL_BIT_FIELD``,
which GCC clears for a bit-field that sits on a byte boundary with a
whole-byte width (``unsigned a : 8`` at offset 0): such a field was stored as
a plain member. From generation 61 the plugin reads ``DECL_C_BIT_FIELD`` and
stores it as a bit-field of that width. A pre-61 gcc-plugin baseline compared
with a newer snapshot of the same header therefore shows
``FIELD_BITFIELD_CHANGED`` (``bits=None`` against ``bits=8``) that the header
does not cause.

A stored field does not say whether it was such a bit-field, so no load-time
rewrite is sound. Comparison annotates the finding instead: only across that
generation boundary, only when the stale operand is a gcc-plugin snapshot,
and only for the exact stale shape (not a bit-field on the stale side, a
whole-byte bit-field on the fresh side). The finding stays in the report with
its rule and reason (ADR-067 record before disposing); a real bit-field edit
of any other shape, or one between snapshots of the same generation, is
untouched.
"""

from __future__ import annotations

from ..model.change import Change
from ..model.change_catalog.kinds import ChangeKind
from ..model.change_catalog.registry import Verdict
from ..model.dwarf_facts import FieldInfo
from ..model.snapshot import AbiSnapshot
from .generation_drift_demotion import GENERATION_DRIFT_REASON, GENERATION_DRIFT_RULE

__all__ = [
    "GCC_BITFIELD_FIX_GENERATION",
    "demote_gcc_byte_bitfield_drift",
    "demote_legacy_bit_offset_drift",
]

#: The first extractor generation whose gcc plugin keeps a byte-aligned
#: bit-field marked as a bit-field.
GCC_BITFIELD_FIX_GENERATION = 61
_GCC_PRODUCER = "gcc-experimental"
#: The values ``diff_types`` writes on ``FIELD_BITFIELD_CHANGED`` for "not a
#: bit-field" and for a whole-byte bit-field width (up to a 128-bit unit).
_NOT_A_BITFIELD = "bits=None"
_WHOLE_BYTE_WIDTHS = frozenset(f"bits={8 * k}" for k in range(1, 17))


def demote_gcc_byte_bitfield_drift(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_generation: int,
    new_generation: int,
) -> list[Change]:
    """Annotate the pre-61 gcc-plugin byte-aligned bit-field artifact as
    ``COMPATIBLE_WITH_RISK`` (see the module docstring)."""
    if old_generation == new_generation:
        return changes
    stale_is_old = old_generation < new_generation
    stale_generation = old_generation if stale_is_old else new_generation
    fresh_generation = new_generation if stale_is_old else old_generation
    stale = old if stale_is_old else new
    if not (
        stale_generation < GCC_BITFIELD_FIX_GENERATION <= fresh_generation
        and stale.ast_producer == _GCC_PRODUCER
    ):
        return changes
    for change in changes:
        if (
            change.kind is not ChangeKind.FIELD_BITFIELD_CHANGED
            or change.effective_verdict is not None
        ):
            continue
        stale_value, fresh_value = (
            (change.old_value, change.new_value)
            if stale_is_old
            else (change.new_value, change.old_value)
        )
        if stale_value != _NOT_A_BITFIELD or fresh_value not in _WHOLE_BYTE_WIDTHS:
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = (
            f"{GENERATION_DRIFT_REASON} (old operand extractor generation "
            f"{old_generation or 'unstated'}, new {new_generation or 'unstated'}; "
            f"the gcc plugin before generation {GCC_BITFIELD_FIX_GENERATION} "
            f"stored a byte-aligned bit-field ({fresh_value}) as a plain member)"
        )
    return changes


def _dwarf_bitfield(snapshot: AbiSnapshot, change: Change) -> FieldInfo | None:
    layout = snapshot.declarations.debug_layout
    record = layout.structs.get(change.symbol) if layout and layout.has_dwarf else None
    if record is None:
        return None
    return next(
        (f for f in record.fields if f.name == change.field_name and f.bit_size > 0),
        None,
    )


def demote_legacy_bit_offset_drift(
    changes: list[Change],
    old: AbiSnapshot,
    new: AbiSnapshot,
    old_generation: int,
    new_generation: int,
) -> None:
    """Recognize the pre-102 high-end offset on two reads of the same binary."""
    if (
        not min(old_generation, new_generation)
        < 102
        <= max(old_generation, new_generation)
    ):
        return
    if not old.binary_sha256 or old.binary_sha256 != new.binary_sha256:
        return
    for change in changes:
        if (
            change.kind is not ChangeKind.TYPE_FIELD_OFFSET_CHANGED
            or change.effective_verdict is not None
        ):
            continue
        a, b = _dwarf_bitfield(old, change), _dwarf_bitfield(new, change)
        if a is None or b is None or a.byte_offset is None:
            continue
        if (a.byte_offset, a.byte_size, a.bit_size, a.type_name) != (
            b.byte_offset,
            b.byte_size,
            b.bit_size,
            b.type_name,
        ):
            continue
        fresh = b if old_generation < new_generation else a
        unit = fresh.legacy_unit_bytes or fresh.byte_size
        if (
            not unit
            or a.bit_offset == b.bit_offset
            or a.bit_offset + b.bit_offset + a.bit_size != 8 * unit
        ):
            continue
        base = 8 * a.byte_offset
        if (change.old_value, change.new_value) != (
            str(base + a.bit_offset),
            str(base + b.bit_offset),
        ):
            continue
        change.effective_verdict = Verdict.COMPATIBLE_WITH_RISK
        change.modulation_rule = GENERATION_DRIFT_RULE
        change.modulation_reason = (
            f"{GENERATION_DRIFT_REASON}: identical binary digest and matching DWARF "
            f"bit-field width and storage location; generations {old_generation} and "
            f"{new_generation} straddle the generation 102 bit-offset correction"
        )
