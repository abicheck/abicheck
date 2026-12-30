# SPDX-License-Identifier: Apache-2.0
"""A local covariant thunk must reach a method exported by both binaries."""

from __future__ import annotations

import pytest

from abicheck.compare.declined_comparisons import declined_scope
from abicheck.compare.secondary_method_vcalls import check_secondary_method_vcalls
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.decline_category import DeclineCategory
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol


@pytest.mark.parametrize(
    ("new_exports_method", "new_slot", "new_word", "verified", "expected"),
    [
        (True, True, -16, True, "change"),
        (True, True, -16, False, "changed from -24 to -16"),
        (True, True, -24, True, None),
        (True, True, None, True, "was unavailable"),
        (True, False, -16, True, "could not be matched"),
        (False, True, -16, True, None),
    ],
)
def test_local_covariant_receiver_uses_the_common_export_as_its_anchor(
    new_exports_method: bool,
    new_slot: bool,
    new_word: int | None,
    verified: bool,
    expected: str | None,
) -> None:
    table = "_ZTV7Factory"
    method = "_ZN7Factory6selectEb"
    thunk = "_ZTcv0_n32_v0_n24_N7Factory6selectEb"
    tops = {table: {"80": -24}} if verified else None
    old = ElfMetadata(
        symbols=[ElfSymbol(method)],
        secondary_covariant_vcalls={table: {"80": (thunk, 72, -24)}},
        secondary_verified_vcall_tops=tops,
    )
    new = ElfMetadata(
        symbols=[ElfSymbol(method)] if new_exports_method else [],
        secondary_covariant_vcalls={table: {"80": (thunk, 72, new_word)}}
        if new_slot
        else None,
        secondary_verified_vcall_tops=tops,
    )

    with declined_scope() as declines:
        changes = check_secondary_method_vcalls(old, new, {table})

    if expected == "change":
        (change,) = changes
        assert change.kind == ChangeKind.VTABLE_THUNK_OFFSET_CHANGED
        assert (change.symbol, change.old_value, change.new_value) == (
            thunk,
            "-24",
            "-16",
        )
        assert not declines
    elif expected is None:
        assert not changes
        assert not declines
    else:
        assert not changes
        (decline,) = declines
        assert decline.entity == table
        assert decline.category == DeclineCategory.COVARIANT_RECEIVER
        assert expected in decline.reason
