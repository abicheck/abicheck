# SPDX-License-Identifier: Apache-2.0
"""Which classes an export mentions is read from its symbol, on every host."""

from __future__ import annotations

import pytest

from abicheck.extract.dwarf_member_slots import NamedClasses

#: Symbol -> the classes its demangled name (written out here) mentions.
_MENTIONED = {
    # lib::make(lib::Point, lib::Color)
    "_ZN3lib4makeENS_5PointENS_5ColorE": ("lib::Point", "lib::Color"),
    # lib::Buffer<int>::size() const
    "_ZNK3lib6BufferIiE4sizeEv": ("lib::Buffer",),
    # vec3::cross(vec3 const&) and n4::v2::f(): names that end in a digit
    "_ZN4vec35crossERKS_": ("vec3",),
    "_ZN2n42v21fEv": ("n4::v2",),
    # a::f(b::C<a::D>*, char[3])
    "_ZN1a1fEPN1b1CINS_1DEEERA3_c": ("b::C", "a::D"),
    # g(std::allocator<X>), h(std::ostream&), k(std::vector<X, std::allocator<X>>)
    "_Z1gSaI1XE": ("std::allocator", "X"),
    "_Z1hRSo": ("std::basic_ostream",),
    "_Z1kSt6vectorI1XSaIS0_EE": ("std::vector", "std::allocator", "X"),
    # E<(Mode)3>::f() and the vtable of n::S
    "_ZN1EIL4Mode3EE1fEv": ("E", "Mode"),
    "_ZTVN1n1SE": ("n::S",),
}


@pytest.mark.parametrize("symbol", _MENTIONED)
def test_a_class_an_export_mentions_is_found(symbol: str) -> None:
    named = NamedClasses([symbol])
    assert [name for name in _MENTIONED[symbol] if name not in named] == []


@pytest.mark.parametrize(
    ("symbols", "name"),
    [
        (["_ZN3lib4makeENS_5PointE"], "lib::Shape"),
        (["_ZN3lib4makeENS_5PointE"], "other::Point"),
        (["_ZN1a1fEv", "_ZN1b1XC1Ev"], "a::X"),
        (["lib_Point", "5Point"], "Point"),
        ([], "Point"),
    ],
)
def test_a_class_no_single_export_mentions_is_not(
    symbols: list[str], name: str
) -> None:
    assert name not in NamedClasses(symbols)
