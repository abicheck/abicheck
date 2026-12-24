# SPDX-License-Identifier: Apache-2.0
"""Damaged debug info may not hang the reader of unnamed records."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abicheck.extract import dwarf_unnamed_records
from abicheck.model.entities import EmbeddedAggregate, EmbeddedAggregateMember

WRAPPERS = ("DW_TAG_const_type", "DW_TAG_volatile_type", "DW_TAG_array_type")


class _Die:
    def __init__(self, tag: str, target: _Die | None = None, name: str = "") -> None:
        self.tag, self.target, self.children = tag, target, []
        self.attributes = {"DW_AT_type": None}
        if name:
            self.attributes["DW_AT_name"] = SimpleNamespace(value=name.encode())

    def iter_children(self) -> list[_Die]:
        return self.children


def _read(monkeypatch, first: _Die) -> dict[str, EmbeddedAggregate] | None:
    monkeypatch.setattr(
        dwarf_unnamed_records, "resolve_die_ref", lambda die, _name, _cu: die.target
    )
    record = _Die("DW_TAG_structure_type")
    record.children = [_Die("DW_TAG_member", first, "s")]
    return dwarf_unnamed_records.owned(record, None, None, lambda *_: ("int", 4))


def _chain(length: int, end: _Die | None) -> list[_Die]:
    links = [_Die(WRAPPERS[i % 3]) for i in range(length)]
    for link, target in zip(links, [*links[1:], end], strict=True):
        link.target = target
    return links


@pytest.mark.parametrize("length", [1, 2, 3, 7])
@pytest.mark.parametrize("back_to", [0, -1])
def test_wrappers_in_a_circle_hold_no_record(monkeypatch, length, back_to):
    links = _chain(length, None)
    links[-1].target = links[back_to]
    assert _read(monkeypatch, links[0]) is None


@pytest.mark.parametrize("length", [1, 3, 12])
def test_wrappers_around_a_record_are_looked_through(monkeypatch, length):
    inner = _Die("DW_TAG_structure_type")
    inner.children = [_Die("DW_TAG_member", None, "x")]
    member = EmbeddedAggregateMember("x", "int", None)
    assert _read(monkeypatch, _chain(length, inner)[0]) == {
        "s": EmbeddedAggregate("struct", (member,))
    }
