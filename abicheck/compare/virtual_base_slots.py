# SPDX-License-Identifier: Apache-2.0
"""Compare identity-anchored Itanium virtual-base conversion slots."""

from __future__ import annotations

from typing import TYPE_CHECKING

from ..demangle import demangle
from ..diff_helpers import make_change
from ..model.change_catalog.kinds import ChangeKind
from ..model.evidence_status import Confidence

if TYPE_CHECKING:
    from ..model.change import Change
    from ..model.elf_facts import ElfMetadata


def _public_slots(meta: ElfMetadata, descriptor: str) -> dict[int, tuple[str, int]]:
    """Map primary-table distances to distinct, verified public virtual bases."""
    accesses = (meta.rtti_access or {}).get(descriptor, {})
    words = (meta.rtti_virtual_base_words or {}).get(descriptor, {})
    if len(words) < 2 or accesses.keys() != words.keys() or not all(accesses.values()):
        return {}
    slots = {
        distance: (base, value)
        for base, (distance, _, value) in words.items()
        if value is not None and value >= 0
    }
    if (
        len(slots) != len(words)
        or sorted(slots) != list(range(24, 24 + 8 * len(words), 8))
        or len({value for _, value in slots.values()}) != len(words)
    ):
        return {}
    return slots


def _rtti_name(descriptor: str) -> str:
    name = demangle(descriptor) or descriptor
    return name.removeprefix("typeinfo for ")


def check_virtual_base_slots(
    old: ElfMetadata, new: ElfMetadata, tables: set[str]
) -> list[Change]:
    """Detect old conversion slots that now reach a different subobject."""
    before = old.rtti_virtual_base_words or {}
    after = new.rtti_virtual_base_words or {}
    descriptors = before.keys() & after.keys()
    changes = []
    for table in sorted(tables):
        descriptor = "_ZTI" + table[4:]
        if descriptor not in descriptors:
            continue
        left, right = _public_slots(old, descriptor), _public_slots(new, descriptor)
        if not left or left.keys() != right.keys():
            continue
        ordered_left = [left[slot][0] for slot in sorted(left)]
        ordered_right = [right[slot][0] for slot in sorted(right)]
        if ordered_left == ordered_right or set(ordered_left) != set(ordered_right):
            continue
        # An old conversion loads the word at its original distance. At a
        # moved slot, the anchored word now denotes a different physical base.
        name = _rtti_name(descriptor)
        changes.append(
            make_change(
                ChangeKind.VIRTUAL_BASE_OFFSET_CHANGED,
                symbol=name,
                name=name,
                old=", ".join(map(_rtti_name, ordered_left)),
                new=", ".join(map(_rtti_name, ordered_right)),
                confidence=Confidence.HIGH,
            )
        )
    return changes
