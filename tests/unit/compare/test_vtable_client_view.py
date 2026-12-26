# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Vtable slots and base lists as an existing client sees them.

The expected answers are written from the Itanium C++ ABI (2.4 for the primary
base, 2.5.2 for the slots) and from which side emits a vtable; the compiled
siblings are in ``tests/test_reach_layout_lanes.py``.
"""

from __future__ import annotations

import pytest

from abicheck.compare.final_class_vtable import grade_final_class_appends
from abicheck.compare.secondary_override import adds_primary_slot, outside_primary_chain
from abicheck.model import (
    AbiSnapshot,
    Fact,
    Function,
    Param,
    RecordType,
    TypeField,
)
from abicheck.model.change import Change
from abicheck.model.change_catalog.kinds import ChangeKind
from abicheck.model.entities import DirectBase


def _class(name: str, *bases: str, virtual: tuple[str, ...] = (), slots=("x",), **kw):
    kw.setdefault("size_bits", 64)
    return RecordType(
        name=name,
        kind="struct",
        bases=list(bases),
        virtual_bases=list(virtual),
        vtable=list(slots),
        cxx_direct_bases_fact=Fact.present(
            (
                *(DirectBase(b, False, "public") for b in bases),
                *(DirectBase(b, True, "public") for b in virtual),
            )
        ),
        **kw,
    )


PLAIN = _class("Plain", slots=(), vptr_offset_bits=None)


@pytest.mark.parametrize(
    ("derived", "others", "ancestor", "outside"),
    [
        (_class("D", "P", "S"), [_class("P"), _class("S")], "P", False),
        (_class("D", "P", "S"), [_class("P"), _class("S")], "S", True),
        # The first base without a vtable pointer is not primary.
        (_class("D", "Plain", "S"), [PLAIN, _class("S")], "S", False),
        # The primary base of the primary base shares its slots as well.
        (_class("D", "M"), [_class("M", "R", "S"), _class("R"), _class("S")], "R", 0),
        (_class("D", "M"), [_class("M", "R", "S"), _class("R"), _class("S")], "S", 1),
        # A virtual base is primary only when nearly empty and nothing else is.
        (_class("D", virtual=("V",)), [_class("V")], "V", False),
        (_class("D", virtual=("V",)), [_class("V", size_bits=128)], "V", True),
        (_class("D", "P", virtual=("V",)), [_class("P"), _class("V")], "V", True),
        # A base this side does not define proves nothing.
        (_class("D", "P", "S"), [_class("S")], "S", False),
    ],
)
def test_only_the_primary_chain_lends_its_slots(
    derived, others, ancestor, outside
) -> None:
    types = {r.name: r for r in (derived, *others)}
    assert outside_primary_chain("D", ancestor, types) is bool(outside)


def _virtual(owner: str, *, inline: bool = False) -> Function:
    return Function(
        name=f"{owner}::f",
        mangled=f"_ZN{len(owner)}{owner}1fEv",
        return_type="int",
        is_virtual=True,
        is_inline=inline,
    )


@pytest.mark.parametrize(
    ("replaced", "adds"),
    [(["S"], True), (["P"], False), (["S", "P"], False), (["S", "T"], True)],
)
def test_one_override_reuses_a_slot_when_any_replaced_one_is_primary(
    replaced, adds
) -> None:
    types = {
        r.name: r
        for r in (_class("D", "P", "S", "T"), _class("P"), _class("S"), _class("T"))
    }
    bases = {f.mangled: f for f in map(_virtual, replaced)}
    own = _virtual("D")
    slots = [(m, own.mangled) for m in bases]
    assert adds_primary_slot(slots, bases, {own.mangled: own}, types) is adds
    # Read backwards no base overrides the derived class.
    back = [(b, a) for a, b in slots]
    assert not adds_primary_slot(back, {own.mangled: own}, bases, types)


F, G = "_ZN1A1fEv", "_ZN1A1gEv"


def _final_side(slots: list[str], **changes) -> AbiSnapshot:
    record = RecordType(
        name="A",
        kind="class",
        is_final=changes.get("final", True),
        bases=[],
        virtual_bases=[],
        vtable=slots,
        vptr_offset_bits=0,
    )
    f = _virtual("A", inline=changes.get("inline_virtual", False))
    functions = [f, Function(name="A::mk", mangled="_ZN1A2mkEv", return_type="A *")]
    if changes.get("constructor", True):
        functions.append(
            Function(
                name="A",
                mangled="_ZN1AC1Ev",
                return_type="void",
                is_inline=changes.get("inline_constructor", False),
            )
        )
    # An implicit copy or destructor is the client's own code, whether or not
    # the backend lists it.
    record.fields = [
        TypeField(name="m", type=t, offset_bits=64) for t in changes.get("holds", ())
    ]
    part = RecordType(name="Part", kind="class", is_trivially_copyable=False)
    if (copy := changes.get("copy", "deleted")) is not None:
        functions.append(
            Function(
                name="A",
                mangled="_ZN1AC1ERKS_",
                return_type="void",
                params=[Param(name="o", type="const A &")],
                is_inline=copy != "library",
                is_deleted=copy == "deleted",
            )
        )
    if (destructor := changes.get("destructor")) is not None:
        functions.append(
            Function(
                name="~A",
                mangled="_ZN1AD1Ev",
                return_type="void",
                is_inline=destructor == "inline",
            )
        )
    return AbiSnapshot(
        library="l", version="1", types=[record, part], functions=functions
    )


@pytest.mark.parametrize(
    ("changes", "new_slots", "harmless"),
    [
        ({}, [F, G], True),
        ({}, [G, F], False),
        ({}, [G], False),
        ({"final": False}, [F, G], False),
        # Unknown, as in debug information, is not final.
        ({"final": None}, [F, G], False),
        # The client writes the vtable address into an object it builds.
        ({"inline_constructor": True}, [F, G], False),
        # An implicit constructor is inline as well.
        ({"constructor": False}, [F, G], False),
        # No key function: each user emits the table.
        ({"inline_virtual": True}, [F, G], False),
        # A copy the client makes stores the address as well.
        ({"copy": "library"}, [F, G], True),
        ({"copy": "inline"}, [F, G], False),
        ({"copy": None}, [F, G], False),
        # So does every destructor that is not trivial.
        ({"destructor": "library", "holds": ["Part"]}, [F, G], True),
        ({"destructor": "inline"}, [F, G], False),
        ({"holds": ["Part"]}, [F, G], False),
        ({"holds": ["Unknown"]}, [F, G], False),
        ({"holds": ["const int[4]", "Part *", "unsigned char"]}, [F, G], True),
    ],
)
@pytest.mark.parametrize(
    ("kind", "symbol"),
    [
        (ChangeKind.TYPE_VTABLE_CHANGED, "A"),
        (ChangeKind.VTABLE_SLOT_COUNT_CHANGED, "_ZTV1A"),
    ],
)
def test_an_append_is_harmless_only_when_no_client_has_a_table(
    changes, new_slots, harmless, kind, symbol
) -> None:
    old, new = _final_side([F], **changes), _final_side(new_slots, **changes)
    change = Change(kind=kind, symbol=symbol, description="d")
    (graded,) = grade_final_class_appends([change], old, new)
    assert (graded.effective_verdict is not None) is harmless
    if harmless:
        assert graded.effective_verdict.value == "COMPATIBLE_WITH_RISK"
