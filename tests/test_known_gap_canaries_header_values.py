# SPDX-License-Identifier: Apache-2.0
"""Canaries for open header-value gaps in ``docs/contribute/known-gaps.md``.

See ``tests/test_known_gap_canaries_extraction.py`` for what to do when one fails.
"""

from __future__ import annotations

import pytest

from abicheck.checker_policy import Verdict
from tests.test_header_only_definitions import _compare

pytestmark = [pytest.mark.integration, pytest.mark.known_gap_canary]


@pytest.mark.parametrize(
    "header,old,new",
    [
        ("struct P {{ int v; }}; constexpr P p{{{}}};", "4", "2 * 2"),
        ("using I = int; template <class T = {}> struct S {{}};", "int *", "I *"),
    ],
)
def test_equal_values_that_are_compared_as_text(tmp_path, header, old, new):
    sides = header.format(old), header.format(new)
    assert _compare(tmp_path, "clang", *sides).verdict is Verdict.API_BREAK


def test_an_unexported_inline_variable_keeps_its_binary_grade(tmp_path):
    sides = "inline int counter = 1;", "inline long counter = 1;"
    assert _compare(tmp_path, "clang", *sides).verdict is Verdict.BREAKING
