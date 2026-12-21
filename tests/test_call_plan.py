# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import pytest

from abiforge.model.aggregate_boundary import CASES, locations
from abiforge.model.call_plan import INTEGER, SSE, Word, boundary, plan


def test_mixed_return_sret_this_and_variadic_register_count():
    assert [s.location for s in plan((), (SSE, INTEGER)).outputs] == ["xmm0", "rax"]
    layout = plan(
        ((SSE, INTEGER),), (INTEGER, INTEGER, INTEGER), method=True, variadic=True
    )
    assert [s.location for s in layout.inputs] == ["rdi", "rsi", "xmm0", "rdx"]
    assert [s.location for s in layout.outputs] == [
        "rax",
        "memory+0",
        "memory+8",
        "memory+16",
    ]
    assert layout.variadic_sse_count == 1
    assert plan(((SSE,),) * 9, variadic=True).variadic_sse_count == 8


def test_partial_word_and_rollback():
    layout = plan(((INTEGER,),) * 5 + ((INTEGER, Word("INTEGER", 4)), (INTEGER,)))
    assert [(s.location, s.offset, s.width) for s in layout.inputs[-3:]] == [
        ("stack+0", 0, 8),
        ("stack+8", 8, 4),
        ("r9", 0, 8),
    ]
    with pytest.raises(ValueError):
        Word("SSE", 16)


@pytest.mark.parametrize("case", CASES)
def test_marker_direction(case):
    for grouped in (True, False):
        expected = locations(case, grouped)
        layout = boundary(case, grouped, expected)
        assert [s.marker() for s in layout.inputs[-3:]] == list(expected)
        with pytest.raises(ValueError, match="byte 0"):
            boundary(case, grouped, (-1, *expected[1:]))
