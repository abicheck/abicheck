# SPDX-License-Identifier: Apache-2.0
"""Which findings the old headers alone place outside the public surface."""

from __future__ import annotations

import pytest

from abicheck.elf_metadata import ElfMetadata, ElfSymbol
from abicheck.model import (
    AbiSnapshot,
    Function,
    Visibility,
    source_name_table as keys,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.identity import EntityId, EntityKind, Record
from abicheck.policy.unused_private_members import unused_private_members

INLINE, EXPORTED, OVERRIDER = "_ZN1C1iEv", "_ZN1C1eEv", "_ZN1C1vEv"
ROWS = {
    f"{keys.UNUSED_PRIVATE}type C::N": "",
    f"{keys.UNUSED_PRIVATE}values C::E": "",
    **{f"{keys.UNUSED_PRIVATE}symbol {s}": "" for s in (INLINE, EXPORTED, OVERRIDER)},
    keys.SCOPE_NAMES_MODELLED: "",
}


def snap(rows: dict[str, str] | None = ROWS, *, elf: bool = True) -> AbiSnapshot:
    functions = [
        Function(
            name="C::m",
            mangled=symbol,
            return_type="int",
            visibility=Visibility.PUBLIC,
            is_virtual=symbol == OVERRIDER,
        )
        for symbol in (INLINE, EXPORTED, OVERRIDER)
    ]
    exports = ElfMetadata(symbols=[ElfSymbol(name=EXPORTED)]) if elf else None
    return AbiSnapshot(
        library="lib.so",
        version="1",
        functions=functions,
        cxx_source_names=rows,
        elf=exports,
    )


def change(kind: ChangeKind, *path: str, symbol: str = "?", leaf: str = "") -> Change:
    entity = None
    if leaf:
        scope = tuple(Record(name, access="public") for name in path)
        entity = EntityId(scope, EntityKind.TYPE, leaf)
    return Change(kind=kind, symbol=symbol, description="", entity_id=entity)


SIZE = ChangeKind.TYPE_SIZE_CHANGED
VALUE = ChangeKind.ENUM_MEMBER_VALUE_CHANGED


@pytest.mark.parametrize(
    ("finding", "outside"),
    [
        (change(SIZE, "C", leaf="N"), True),
        (change(SIZE, "C", "N", leaf="Inner"), True),
        (change(SIZE, leaf="C"), False),
        (change(SIZE, "D", leaf="N"), False),
        (change(SIZE, leaf="N"), False),
        (change(VALUE, "C", leaf="E"), True),
        # Its size is stored in the class, whoever reads it.
        (change(ChangeKind.ENUM_UNDERLYING_SIZE_CHANGED, "C", leaf="E"), False),
        (change(ChangeKind.FUNC_RETURN_CHANGED, symbol=INLINE), True),
        (change(ChangeKind.FUNC_RETURN_CHANGED, symbol=EXPORTED), False),
        (change(ChangeKind.FUNC_VIRTUAL_REMOVED, symbol=OVERRIDER), False),
        (change(ChangeKind.TYPE_REMOVED, symbol="N"), False),
    ],
)
def test_only_what_no_consumer_refers_to_is_outside(
    finding: Change, outside: bool
) -> None:
    assert unused_private_members(snap()).concerns(finding) is outside


def test_missing_evidence_keeps_the_finding() -> None:
    inline = change(ChangeKind.FUNC_RETURN_CHANGED, symbol=INLINE)
    nested = change(SIZE, "C", leaf="N")
    # No export table: the symbol may be exported.
    assert not unused_private_members(snap(elf=False)).concerns(inline)
    # Headers read without the scope facts, or not read at all.
    unread = {k: v for k, v in ROWS.items() if k != keys.SCOPE_NAMES_MODELLED}
    for rows in (unread, {}, None):
        members = unused_private_members(snap(rows))
        assert not members.concerns(inline)
        assert not members.concerns(nested)
