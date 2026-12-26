# SPDX-License-Identifier: Apache-2.0
"""Which classes the exported symbols name, read without a demangler."""

from __future__ import annotations

import pytest

from abicheck.extract.dwarf_member_slots import of_exports
from abicheck.model.elf_facts import ElfMetadata


@pytest.mark.parametrize(
    ("symbol", "named"),
    [
        ("_ZNK3lib6BufferIiE4sizeEv", ["lib::Buffer"]),
        ("_ZTVN3lib7DerivedE", ["lib::Derived"]),
        # A class that only a parameter names, through a substitution.
        ("_ZN3lib4makeENS_5PointENS_5ColorENS_4ModeEj", ["lib::Point", "lib::Mode"]),
        # A length after a literal, an array bound and a template parameter.
        ("_ZN1n3BoxILi12E5InnerE3getERA10_T0_", ["n::Box", "n::Box::Inner", "Inner"]),
        # A digit that belongs to a name is not a length.
        ("_ZN1n6Int32tC1Ev", ["n::Int32t"]),
        ("_ZN2v11X6anchorEv", ["v1::X"]),
        ("_ZN2v13vec3Id4E1a3b124nameEv", ["v1::vec", "b12::name"]),
        (
            "_ZN1n4openERKSsSaIcE",
            ["std::string", "std::basic_string", "std::allocator"],
        ),
        ("_ZNSt6vectorI3KeyE4pushES0_", ["std::vector", "Key"]),
    ],
)
def test_a_mangled_name_gives_its_classes(symbol: str, named: list[str]) -> None:
    classes = of_exports(ElfMetadata(), [symbol]).classes
    assert [name for name in named if name not in classes] == []
    assert "n::Absent" not in classes
    assert "lib::Absent" not in classes


def test_one_symbol_names_the_whole_class() -> None:
    classes = of_exports(ElfMetadata(), ["_ZN1a1XC1Ev", "_ZN1b1YC1Ev", "c_f"]).classes
    assert "a::X" in classes
    assert "b::Y" in classes
    assert "a::Y" not in classes
    assert "c_f" not in classes
