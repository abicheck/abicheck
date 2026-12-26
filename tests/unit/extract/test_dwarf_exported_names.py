# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""The classes an export mentions are read without a demangler."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.elf_metadata import parse_elf_metadata
from abicheck.extract.dwarf_member_slots import ExportedNames

#: What the demangler spells out for a code letter, or adds of its own.
_NOT_WRITTEN = frozenset(
    "bool char char8_t char16_t char32_t wchar_t short int long unsigned signed "
    "float double __int128 __float128 void const volatile true false abi".split()
)
_SCOPED = re.compile(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*")


@pytest.mark.parametrize(
    ("symbol", "named", "absent"),
    [
        ("_ZN3lib4makeENS_5PointE", ["lib", "lib::Point", "lib::make"], ["Point2"]),
        ("_ZNK3lib6BufferIiE4sizeEv", ["lib::Buffer"], ["lib::Point"]),
        # A digit ends one identifier and the next length follows it.
        ("_ZN2v110Reader1234openEv", ["v1", "v1::Reader1234"], ["v1::Writer"]),
        ("_ZN3lib3runESt6vectorINS_4ItemESaIS1_EE", ["std::vector", "lib::Item"], []),
        # Substitutions, literals and array bounds are no lengths.
        ("_Z1fRA3_KcN1n1AILj3EEES3_", ["n::A", "f"], ["Kc"]),
        # Not C++, and a length that runs past the end.
        ("lib_4make", [], ["make"]),
        ("_Z9ab", [], ["ab"]),
    ],
)
def test_the_parts_that_a_symbol_writes(
    symbol: str, named: list[str], absent: list[str]
) -> None:
    names = ExportedNames([symbol])
    assert [n for n in named if n not in names] == []
    assert [n for n in absent if n in names] == []


def test_the_parts_of_a_name_come_from_one_export() -> None:
    names = ExportedNames(["_ZN1a1xEv", "_ZN1c1bEv"])
    assert "a" in names and "c::b" in names
    assert "a::b" not in names


def _demangled(symbols: list[str]) -> list[str]:
    tool = shutil.which("c++filt")
    assert tool is not None
    done = subprocess.run(
        [tool], input="\n".join(symbols), capture_output=True, text=True, check=True
    )
    return done.stdout.splitlines()


@pytest.mark.integration
@pytest.mark.skipif(
    not (shutil.which("g++") and shutil.which("c++filt")), reason="needs g++, c++filt"
)
def test_no_name_that_the_demangler_prints_is_missed() -> None:
    """Every export of libstdc++, with the demangler as the oracle."""
    found = subprocess.run(
        ["g++", "-print-file-name=libstdc++.so.6"],
        capture_output=True,
        text=True,
        check=True,
    )
    metadata = parse_elf_metadata(Path(found.stdout.strip()).resolve())
    symbols = sorted({s.name for s in metadata.symbols if s.name.startswith("_ZN")})
    checked = 0
    missed = []
    for symbol, text in zip(symbols, _demangled(symbols), strict=True):
        # The standard abbreviations (``Ss`` for std::string) write no name.
        if re.search(r"S[absiod]", symbol):
            continue
        names = ExportedNames([symbol])
        function = text.partition("(")[0]
        for scoped in _SCOPED.findall(function):
            if scoped in _NOT_WRITTEN or "operator" in scoped:
                continue
            checked += 1
            if scoped not in names:
                missed.append((scoped, symbol))
    assert checked > 500
    assert missed == []
