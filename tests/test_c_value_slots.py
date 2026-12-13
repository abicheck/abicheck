# SPDX-License-Identifier: Apache-2.0
"""C value-slot parsing for persisted declarator spellings."""

from abicheck.compare.c_value_slots import _array_suffix_start


def test_array_suffix_recognizes_fixed_and_incomplete_dimensions() -> None:
    spelling = "signed char[ 12 ] [] [3]"
    assert spelling[: _array_suffix_start(spelling)] == "signed char"


def test_array_suffix_ignores_nested_non_array_text() -> None:
    spelling = "char" + "[ ]" * 512 + "[n + 1]"
    assert _array_suffix_start(spelling) == len(spelling)
