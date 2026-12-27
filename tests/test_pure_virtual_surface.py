# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""A method that is pure virtual on both sides is compared without headers.

Bug class: a declaration with no exported symbol was left out of a comparison
that reads the public surface from the export table. It belongs to the surface
exactly when its class does.
"""

from __future__ import annotations

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, Function, Param, RecordType, TypeField
from abicheck.model.elf_facts import ElfMetadata, ElfSymbol


def _side(
    returns: str, *, use: str = "I *", pure: bool = True, extra=(), fields=("a", "b")
) -> AbiSnapshot:
    names = ["use", *(f.mangled for f in extra)]
    return AbiSnapshot(
        library="l.so",
        version="1",
        elf=ElfMetadata(symbols=[ElfSymbol(name=n) for n in names]),
        types=[
            RecordType(name="I", kind="struct", size_bits=64, vptr_offset_bits=0),
            RecordType(name="Holder", kind="struct", fields=[TypeField("i", "I *")]),
            RecordType(name="Other", kind="struct", size_bits=8),
            RecordType(
                name="R",
                kind="struct",
                size_bits=64,
                fields=[
                    TypeField(name=n, type="int", offset_bits=32 * i)
                    for i, n in enumerate(fields)
                ],
            ),
        ],
        functions=[
            Function(
                name="use",
                mangled="use",
                return_type="int",
                params=[Param(name="p", type=use)],
            ),
            Function(
                name="I::get",
                mangled="_ZN1I3getEv",
                return_type=returns,
                is_virtual=True,
                is_pure_virtual=pure,
            ),
            *extra,
        ],
    )


def _kinds(old: AbiSnapshot, new: AbiSnapshot) -> set[tuple[str, str]]:
    return {(c.kind.value, c.symbol) for c in compare(old, new).changes}


CHANGED = ("func_return_changed", "_ZN1I3getEv")


@pytest.mark.parametrize("use", ["I *", "const I &", "Holder *"])
@pytest.mark.parametrize(
    ("before", "after"), [("int", "double"), ("int", "long"), ("char *", "int")]
)
def test_a_return_type_change_is_reported(use, before, after) -> None:
    assert CHANGED in _kinds(_side(before, use=use), _side(after, use=use))


def test_an_exported_member_makes_the_class_public() -> None:
    dtor = Function(name="I::~I", mangled="_ZN1ID2Ev", return_type="void")
    sides = [_side(r, use="int", extra=(dtor,)) for r in ("int", "double")]
    assert CHANGED in _kinds(*sides)


@pytest.mark.parametrize("use", ["int", "Other *"])
def test_a_class_no_export_reaches_stays_out(use) -> None:
    assert CHANGED not in _kinds(_side("int", use=use), _side("double", use=use))


def test_an_unchanged_method_is_silent() -> None:
    assert not _kinds(_side("int"), _side("int"))


def test_a_type_only_the_method_names_is_public() -> None:
    old, new = _side("R *"), _side("R *", fields=("b", "a"))
    assert ("type_field_offset_changed", "R") in _kinds(old, new)
