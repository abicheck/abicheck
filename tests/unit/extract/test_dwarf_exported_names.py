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
from abicheck.extract.dwarf_member_slots import of_exports
from abicheck.model.elf_facts import ElfMetadata

#: What the demangler spells out for a code letter, or adds of its own.
_NOT_WRITTEN = frozenset(
    "bool char char8_t char16_t char32_t wchar_t short int long unsigned signed "
    "float double __int128 __float128 void const volatile true false abi".split()
)
_SCOPED = re.compile(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*")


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
    library = Path(found.stdout.strip()).resolve()
    if not library.is_file():
        pytest.skip(
            "requires the ELF libstdc++.so.6, unavailable for this compiler target"
        )
    metadata = parse_elf_metadata(library)
    symbols = sorted({s.name for s in metadata.symbols if s.name.startswith("_ZN")})
    checked = 0
    missed = []
    for symbol, text in zip(symbols, _demangled(symbols), strict=True):
        # An abbreviation (``Si`` for std::istream) stands for template arguments
        # that the demangler spells out and the symbol does not.
        if re.search(r"S[absiod]", symbol):
            continue
        names = of_exports(ElfMetadata(), [symbol]).classes
        function = text.partition("(")[0]
        for scoped in _SCOPED.findall(function):
            if scoped in _NOT_WRITTEN or "operator" in scoped:
                continue
            checked += 1
            if scoped not in names:
                missed.append((scoped, symbol))
    assert checked > 500
    assert missed == []
