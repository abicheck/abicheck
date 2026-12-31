# SPDX-License-Identifier: Apache-2.0
"""The direct-slot detector requires a complete public identity mapping."""

import pytest

from abicheck.compare.virtual_base_slots import check_virtual_base_slots
from abicheck.diff_elf_layout import _class_name
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.covariant_vbase import VbaseWord
from abicheck.model.elf_facts import ElfMetadata


@pytest.mark.parametrize(
    ("public", "second", "expected"),
    [
        (True, (24, 8, 16), True),
        (False, (24, 8, 16), False),
        (True, (24, 8, None), False),
        (True, (24, 8, 24), False),
        (True, (32, 0, 16), False),
    ],
    ids=["reordered", "nonpublic", "unavailable", "coincident", "ambiguous"],
)
def test_virtual_base_slot_change_requires_distinct_public_word_targets(
    public: bool, second: VbaseWord, expected: bool
) -> None:
    descriptor = "_ZTI6Direct"
    left, right = "_ZTI2V0", "_ZTI2V1"
    old = ElfMetadata(
        rtti_access={descriptor: {left: True, right: True}},
        rtti_virtual_base_words={descriptor: {left: (24, 8, 16), right: (32, 0, 24)}},
    )
    new = ElfMetadata(
        rtti_access={descriptor: {left: True, right: public}},
        rtti_virtual_base_words={descriptor: {left: (32, 0, 24), right: second}},
    )
    changes = check_virtual_base_slots(
        old, new, {"_ZTV6Direct"}, class_name=_class_name
    )
    if expected:
        (change,) = changes
        assert change.kind == ChangeKind.VIRTUAL_BASE_OFFSET_CHANGED
        assert (change.symbol, change.old_value, change.new_value) == (
            "Direct",
            "V0, V1",
            "V1, V0",
        )
    else:
        assert not changes
