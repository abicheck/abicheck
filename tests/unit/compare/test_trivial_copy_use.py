# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""Losing trivial copyability breaks a binary only through a by-value call."""

from __future__ import annotations

import pytest

from abicheck.checker import compare
from abicheck.model import AbiSnapshot, Function, Param, RecordType, TypeField, Variable
from abicheck.pe_metadata import PeMetadata


def _side(trivial: bool, calls: bool | None, use: dict) -> AbiSnapshot:
    record = RecordType(
        name="T",
        kind="struct",
        size_bits=32,
        fields=[TypeField(name="x", type="int", offset_bits=0)],
        is_trivially_copyable=trivial,
        trivial_for_calls=calls,
    )
    holder = RecordType(
        name="Ops",
        kind="struct",
        size_bits=64,
        fields=[TypeField(name="f", type=use.get("field", "int"), offset_bits=0)],
    )
    return AbiSnapshot(
        library="l",
        version="1",
        from_headers=True,
        types=[record, holder],
        typedefs=use.get("typedefs", {}),
        functions=[
            Function(
                name="f",
                mangled="f",
                return_type=use.get("returns", "void"),
                params=[Param(name="p", type=use.get("param", "Ops *"))],
            )
        ],
        variables=[
            Variable(name="v", mangled="v", type=use.get("variable", "int")),
        ],
    )


def _severity(
    use: dict, calls: tuple[bool | None, bool | None], pe: bool = False
) -> str:
    old, new = _side(True, calls[0], use), _side(False, calls[1], use)
    if pe:
        old.pe, new.pe = PeMetadata(), PeMetadata()
    (change,) = [
        c
        for c in compare(old, new).changes
        if c.kind.value == "trivially_copyable_lost" and c.symbol == "T"
    ]
    return change.effective_verdict.value if change.effective_verdict else "BREAKING"


BY_VALUE = {
    "parameter": {"param": "T"},
    "const_parameter": {"param": "const T"},
    "return": {"returns": "T"},
    "alias": {"param": "U", "typedefs": {"U": "T"}},
    "alias_of_an_alias": {"param": "V", "typedefs": {"U": "T", "V": "const U"}},
    "template_argument": {"param": "std::pair<T, int> *"},
    "callback_field": {"field": "void (*)(T)"},
    "callback_alias": {"param": "cb", "typedefs": {"cb": "T (*)(int)"}},
    "callback_variable": {"variable": "int (*)(int, T)"},
}
BY_ADDRESS = {
    "pointer": {"param": "T *"},
    "reference": {"param": "const T &", "returns": "T *"},
    "pointer_to_const": {"param": "T const *"},
    "alias_of_a_pointer": {"param": "P", "typedefs": {"P": "T *"}},
    "stored": {"field": "T", "variable": "T"},
    "callback": {"field": "void (*)(T *)"},
}


@pytest.mark.parametrize("use", BY_VALUE)
@pytest.mark.parametrize("calls", [(True, False), (None, None), (True, None)])
def test_a_by_value_use_keeps_the_break(use: str, calls) -> None:
    assert _severity(BY_VALUE[use], calls) == "BREAKING"


@pytest.mark.parametrize("use", BY_ADDRESS)
def test_without_one_it_is_a_source_break(use: str) -> None:
    assert _severity(BY_ADDRESS[use], (True, False)) == "API_BREAK"


@pytest.mark.parametrize("use", {**BY_VALUE, **BY_ADDRESS})
def test_an_unchanged_call_trait_is_a_source_break(use: str) -> None:
    """An added ``operator=`` changes the trait and no call."""
    assert _severity({**BY_VALUE, **BY_ADDRESS}[use], (True, True)) == "API_BREAK"


@pytest.mark.parametrize("use", BY_VALUE)
def test_the_call_trait_proves_nothing_on_windows(use: str) -> None:
    """MSVC returns a class with a user-provided ``operator=`` in memory."""
    assert _severity(BY_VALUE[use], (True, True), pe=True) == "BREAKING"


@pytest.mark.parametrize("use", BY_ADDRESS)
def test_an_unused_type_is_a_source_break_on_windows(use: str) -> None:
    assert _severity(BY_ADDRESS[use], (True, True), pe=True) == "API_BREAK"
