# SPDX-License-Identifier: Apache-2.0
# Copyright The abicheck Authors
"""An enumeration DIE states its scope only where its producer could have."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from abicheck.extract.dwarf_enum_type import enum_type_facts


@pytest.mark.parametrize(
    ("attributes", "version", "expected"),
    [
        ({"DW_AT_type": 1, "DW_AT_enum_class": 1}, 4, ("unsigned int", True)),
        ({"DW_AT_type": 1, "DW_AT_enum_class": 1}, 3, ("unsigned int", True)),
        ({"DW_AT_type": 1}, 5, ("unsigned int", False)),
        ({"DW_AT_type": 1}, 4, ("unsigned int", False)),
        ({"DW_AT_type": 1}, 3, ("unsigned int", None)),
        # Without its type the enum says too little to compare.
        ({"DW_AT_enum_class": 1}, 5, ("int", None)),
        ({}, 5, ("int", None)),
    ],
)
def test_the_scope_follows_the_attributes(attributes, version, expected) -> None:
    die = SimpleNamespace(
        attributes={k: SimpleNamespace(value=v) for k, v in attributes.items()}
    )
    cu = SimpleNamespace(header=SimpleNamespace(version=version))
    assert enum_type_facts(die, cu, lambda *_: ("unsigned int", 4)) == expected
