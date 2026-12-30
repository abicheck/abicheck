# SPDX-License-Identifier: Apache-2.0
"""Checks for the ELF references that corroborate local RTTI and vcall words."""

from __future__ import annotations

from io import BytesIO
from unittest.mock import Mock

import pytest
from elftools.elf.sections import Symbol

from abicheck.extract import elf_rtti_access as rtti


@pytest.mark.parametrize(
    ("reference", "section", "kind", "name", "size", "data", "matches"),
    [
        (("symbol", 1, 0), 2, "STT_OBJECT", "_ZTS1A", 3, b"1A\0", True),
        (("address", 128, 0), 2, "STT_OBJECT", "_ZTS1A", 3, b"1A\0", True),
        (("symbol", 1, 0), 2, "STT_OBJECT", "_ZTS1B", 3, b"1A\0", False),
        (("symbol", 1, 0), 2, "STT_FUNC", "_ZTS1A", 3, b"1A\0", False),
        (("symbol", 1, 0), "SHN_UNDEF", "STT_OBJECT", "_ZTS1A", 3, b"1A\0", False),
        (("symbol", 1, 0), 2, "STT_OBJECT", "_ZTS1A", 4, b"1A\0", False),
        (("symbol", 1, 0), 2, "STT_OBJECT", "_ZTS1A", 3, b"1B\0", False),
        (("address", 128, 1), 2, "STT_OBJECT", "_ZTS1A", 3, b"1A\0", False),
        (None, 2, "STT_OBJECT", "_ZTS1A", 3, b"1A\0", False),
    ],
)
def test_typeinfo_name_needs_the_matching_loaded_spelling(
    monkeypatch, reference, section, kind, name, size, data, matches
) -> None:
    symbol = Symbol(
        {
            "st_shndx": section,
            "st_info": {"type": kind},
            "st_size": size,
            "st_value": 128,
        },
        name,
    )
    monkeypatch.setattr(rtti, "symbol_at", lambda table, index: symbol)
    elf = Mock(stream=BytesIO(data))
    elf.address_offsets.side_effect = lambda address, size: (
        [0] if address == 128 else []
    )
    assert rtti._matches_typeinfo_name(elf, Mock(), "1A", reference) is matches


@pytest.mark.parametrize(
    ("reference", "section", "kind", "expected"),
    [
        (("symbol", 1, 0), 2, "STT_FUNC", "_ZN1A1fEv"),
        (("symbol", 1, 0), 2, "STT_OBJECT", None),
        (("symbol", 1, 0), "SHN_UNDEF", "STT_FUNC", None),
        (("symbol", 1, 0), 0, "STT_FUNC", None),
        (("symbol", 0, 0), 2, "STT_FUNC", None),
        (("symbol", 2, 0), 2, "STT_FUNC", None),
        (("address", 128, 0), 2, "STT_FUNC", "_ZN1A1fEv"),
        (("address", 129, 0), 2, "STT_FUNC", None),
        (("address", 128, 1), 2, "STT_FUNC", None),
        (None, 2, "STT_FUNC", None),
    ],
)
def test_first_slot_needs_a_defined_method(
    monkeypatch, reference, section, kind, expected
) -> None:
    symbol = Symbol(
        {"st_shndx": section, "st_info": {"type": kind}},
        "_ZN1A1fEv",
    )
    read_symbol = Mock(return_value=symbol)
    monkeypatch.setattr(rtti, "symbol_at", read_symbol)
    table = Mock()
    table.num_symbols.return_value = 2

    assert rtti._defined_method_name(reference, table, {128: "_ZN1A1fEv"}) == expected
    if reference == ("symbol", 1, 0):
        read_symbol.assert_called_once_with(table, 1)
    else:
        read_symbol.assert_not_called()
