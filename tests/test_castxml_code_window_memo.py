# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""The parse-scoped `_code_window` memo answers exactly what the uncached
reader does, never across two lists, and stays off in reference mode."""

from __future__ import annotations

import types

import pytest

from abicheck.extract.headers.castxml import calling_convention as cc
from abicheck.model.execution_cache import REFERENCE_MODE_ENV_VAR

_LINES = [
    "/* c */ int a;",
    'const char *s = "x;{";',
    "#define M(x) \\",
    "  x",
    "template <>",
    "void f<int>(int); // tail",
    "struct S { void g(); };",
]


def _ctx() -> types.SimpleNamespace:
    return types.SimpleNamespace(code_window_cache={})


@pytest.mark.parametrize("line_no", range(1, len(_LINES) + 1))
def test_memoized_window_matches_the_reader(line_no: int) -> None:
    ctx = _ctx()
    first = cc._ctx_code_window(ctx, _LINES, line_no)
    again = cc._ctx_code_window(ctx, _LINES, line_no)
    assert first == again == cc._code_window(_LINES, line_no)
    assert len(ctx.code_window_cache) == 1


def test_a_different_list_is_never_served_anothers_window() -> None:
    ctx = _ctx()
    other = [line.replace("f<int>", "h<long>") for line in _LINES]
    assert cc._ctx_code_window(ctx, _LINES, 6) == cc._code_window(_LINES, 6)
    got = cc._ctx_code_window(ctx, other, 6)
    assert got == cc._code_window(other, 6)
    assert "h<long>" in got[0]


def test_reference_mode_bypasses_the_memo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(REFERENCE_MODE_ENV_VAR, "1")
    ctx = _ctx()
    assert cc._ctx_code_window(ctx, _LINES, 6) == cc._code_window(_LINES, 6)
    assert ctx.code_window_cache == {}
