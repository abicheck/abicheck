# SPDX-License-Identifier: Apache-2.0
"""Whether two spellings in a template pattern name one type."""

from __future__ import annotations

import pytest

from abicheck.compare.pattern_types import PatternTypes
from abicheck.compare.template_default_uses import _completed

TYPEDEFS = {
    "num": "int",
    "chain": "num",
    "ptr": "int *",
    "fn": "int (*)(int)",
    "n::num": "long",
    "n::K::own": "char",
    "vec": "Vec<num>",
}
SIDE = PatternTypes(TYPEDEFS, frozenset({"n::S", "S"}), {})
PLAIN = PatternTypes({}, frozenset({"n::S", "S"}), {})


@pytest.mark.parametrize(
    ("old", "new", "scope"),
    [
        ("int", "num", ""),
        ("int", "chain", ""),
        ("int *", "num *", ""),
        ("int[4]", "num[4]", ""),
        ("int (*)(int)", "num (*)(num)", ""),
        ("const int &", "const num &", ""),
        ("Vec<int> *", "vec *", ""),
        ("int **", "ptr *", ""),
        ("long *", "num *", "n::K"),
        ("char *", "own *", "n::K"),
        ("long", "n::num", ""),
    ],
)
def test_an_alias_names_its_target(old: str, new: str, scope: str) -> None:
    assert PLAIN.same(old, SIDE, new, scope)
    assert SIDE.same(new, PLAIN, old, scope)


@pytest.mark.parametrize(
    ("old", "new", "scope"),
    [
        ("long *", "num *", ""),
        ("int *", "num *", "n::K"),
        # ``const ptr`` is ``int *const``, not ``const int *``.
        ("const int *", "const ptr", ""),
        # A name only one side knows as an alias was retargeted or lost.
        ("num *", "const num *", ""),
        ("type-param-0", "type-param-1", ""),
        ("S", "n::S", ""),
    ],
)
def test_another_type_stays_another_type(old: str, new: str, scope: str) -> None:
    assert not PLAIN.same(old, SIDE, new, scope)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Bx<int> const&", "Bx<int, a1> const&"),
        ("Bx<int, a3>", "Bx<int, a3>"),
        ("Bx<Bx<int>>", "Bx<Bx<int, a1>, a1>"),
        ("Pair<int>", "Pair<int, Vec<int>>"),
        ("Pair<Bx<int>>*", "Pair<Bx<int, a1>, Vec<Bx<int, a1>>>*"),
        ("n::Bx<int>", "n::Bx<int>"),
        ("Need<>", "Need<>"),
    ],
)
def test_omitted_arguments_are_written_out(text: str, expected: str) -> None:
    defaults = {
        "Bx": (None, "a1"),
        "Pair": (None, "Vec<type-param-0>"),
        "Need": (None, "a1"),
    }
    assert _completed(text, defaults) == expected
