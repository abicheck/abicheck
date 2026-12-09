# SPDX-License-Identifier: Apache-2.0
"""The C-speed path of ``check_json_container_budget`` decides exactly what
the token-by-token scan decides, for any bytes."""

from __future__ import annotations

import json

import pytest
from hypothesis import given, settings, strategies as st

from abicheck.storage.json_budget import (
    DEFAULT_MAX_JSON_NESTING_DEPTH,
    JsonContainerBudgetExceeded,
    JsonNestingTooDeepError,
    _check_token_by_token,
    _within_budget,
    check_json_container_budget,
)


def _oracle(value: object, depth: int = 0) -> tuple[int, int]:
    """(allocations, nesting depth) of a decoded JSON value: each container,
    key and scalar is one ``json.loads`` allocation."""
    if isinstance(value, dict):
        nodes, deepest = 1, depth + 1
        for v in value.values():
            n, d = _oracle(v, depth + 1)
            nodes += 1 + n
            deepest = max(deepest, d)
        return nodes, deepest
    if isinstance(value, list):
        nodes, deepest = 1, depth + 1
        for v in value:
            n, d = _oracle(v, depth + 1)
            nodes += n
            deepest = max(deepest, d)
        return nodes, deepest
    return 1, depth


_json = st.recursive(
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False)
    | st.text(),
    lambda inner: (
        st.lists(inner, max_size=5) | st.dictionaries(st.text(), inner, max_size=5)
    ),
    max_leaves=40,
)


def _outcome(fn, raw: bytes, budget: int) -> str:
    try:
        fn(raw, budget)
    except JsonContainerBudgetExceeded as exc:
        return f"count:{exc.args}"
    except JsonNestingTooDeepError as exc:
        return f"depth:{exc.args}"
    return "ok"


@settings(max_examples=400, deadline=None)
@given(_json, st.sampled_from([None, 0, 2]), st.booleans(), st.integers(0, 3))
def test_valid_json_matches_decoded_oracle(value, indent, ascii_only, slack):
    raw = json.dumps(value, indent=indent, ensure_ascii=ascii_only).encode()
    nodes, _ = _oracle(value)
    check_json_container_budget(raw, nodes + slack)
    # Decided by the fast path itself, including escaped strings.
    assert _within_budget(raw, nodes + slack)
    with pytest.raises(JsonContainerBudgetExceeded):
        check_json_container_budget(raw, nodes - 1)


_noise = st.binary(max_size=200) | st.lists(
    st.sampled_from(
        [
            b"{",
            b"}",
            b"[",
            b"]",
            b'"',
            b"\\",
            b"1",
            b"-",
            b"e",
            b"true",
            b"nul",
            b"x",
            b" ",
            b",",
            b":",
            b"\n",
            b"1.5e+3",
            b'"a"',
            b"falsetrue",
        ]
    ),
    max_size=60,
).map(b"".join)


@settings(max_examples=1500, deadline=None)
@given(_noise, st.integers(0, 40))
def test_any_bytes_match_token_scan(raw, budget):
    assert _outcome(check_json_container_budget, raw, budget) == _outcome(
        _check_token_by_token, raw, budget
    )


@pytest.mark.parametrize(
    "depth", [1, DEFAULT_MAX_JSON_NESTING_DEPTH, DEFAULT_MAX_JSON_NESTING_DEPTH + 1]
)
@pytest.mark.parametrize("shape", ["[{}]", '{"k":{}}'])
def test_depth_boundary(depth, shape):
    open_, close = (b"[", b"]") if shape == "[{}]" else (b'{"k":', b"}")
    raw = open_ * depth + b"0" + close * depth
    if depth > DEFAULT_MAX_JSON_NESTING_DEPTH:
        with pytest.raises(JsonNestingTooDeepError):
            check_json_container_budget(raw, 10**9)
    else:
        check_json_container_budget(raw, 10**9)


def test_close_before_open_keeps_clamped_depth():
    """The token loop never lets depth go negative; ``]]`` up front must not
    hide a later over-deep run from the check."""
    over = DEFAULT_MAX_JSON_NESTING_DEPTH + 1
    raw = b"]]" + b"[" * over + b"]" * over
    with pytest.raises(JsonNestingTooDeepError):
        check_json_container_budget(raw, 10**9)


@settings(max_examples=600, deadline=None)
@given(_noise, st.integers(0, 40), st.integers(1, 9))
def test_any_chunk_size_matches_token_scan(raw, budget, chunk):
    # Tiny chunks put a boundary inside almost every word and bracket run:
    # the outcome must still be the exact token scan's.
    import abicheck.storage.json_budget as jb

    saved = jb._FAST_PATH_CHUNK
    jb._FAST_PATH_CHUNK = chunk
    try:
        assert _outcome(check_json_container_budget, raw, budget) == _outcome(
            _check_token_by_token, raw, budget
        )
    finally:
        jb._FAST_PATH_CHUNK = saved


@settings(max_examples=200, deadline=None)
@given(_json, st.integers(1, 7))
def test_valid_json_any_chunk_size_matches_oracle(value, chunk):
    import abicheck.storage.json_budget as jb

    raw = json.dumps(value).encode()
    nodes, _ = _oracle(value)
    saved = jb._FAST_PATH_CHUNK
    jb._FAST_PATH_CHUNK = chunk
    try:
        check_json_container_budget(raw, nodes)
        with pytest.raises(JsonContainerBudgetExceeded):
            check_json_container_budget(raw, nodes - 1)
    finally:
        jb._FAST_PATH_CHUNK = saved


@pytest.mark.parametrize("chunk_size", [32, 33, 63, 64])
def test_escaped_strings_stay_on_fast_path_across_chunks(monkeypatch, chunk_size):
    import abicheck.storage.json_budget as jb

    value = [13, 'quoted "[[]]"', '\\"', "line\nfeed", "\\u005b", "á"] * 20
    raw = json.dumps(value).encode()
    budget, _ = _oracle(value)
    monkeypatch.setattr(jb, "_FAST_PATH_CHUNK", chunk_size)
    assert _within_budget(raw, budget)
    assert _outcome(check_json_container_budget, raw, budget - 1) == _outcome(
        _check_token_by_token, raw, budget - 1
    )


def test_escape_dense_chunk_uses_the_token_scan(monkeypatch):
    import abicheck.storage.json_budget as jb

    monkeypatch.setattr(jb, "_FAST_PATH_BACKSLASH_LIMIT", 8)
    raw = json.dumps(['\\"[' * 24, {}]).encode()
    assert not _within_budget(raw, 3)
    assert _outcome(check_json_container_budget, raw, 3) == "ok"
    assert _outcome(check_json_container_budget, raw, 2) == _outcome(
        _check_token_by_token, raw, 2
    )


def test_over_budget_payload_is_rejected_after_one_chunk(monkeypatch):
    """The fast path stops at the first chunk past the budget instead of
    splitting the whole payload first (review: peak memory grew with the
    payload, not the budget)."""
    import abicheck.storage.json_budget as jb

    seen: list[int] = []
    real = jb.Counter

    def counting(words):
        seen.append(1)
        return real(words)

    monkeypatch.setattr(jb, "_FAST_PATH_CHUNK", 1 << 10)
    monkeypatch.setattr(jb, "Counter", counting)
    raw = b"[" + b",".join([b'"s"'] * 100_000) + b"]"
    assert not jb._within_budget(raw, 10)
    assert len(seen) == 1


@pytest.mark.parametrize("budget", [5, 10**6])
def test_a_long_string_across_a_chunk_end_does_not_grow_the_chunk(monkeypatch, budget):
    """A string crossing a chunk end may extend that chunk only up to twice
    the chunk size; a longer one goes to the token loop rather than
    copying the whole string into the fast path (review follow-up)."""
    import abicheck.storage.json_budget as jb

    sizes: list[int] = []
    real = jb.Counter

    def counting(words):
        sizes.append(len(words))
        return real(words)

    monkeypatch.setattr(jb, "_FAST_PATH_CHUNK", 64)
    monkeypatch.setattr(jb, "Counter", counting)
    raw = b"[" + b"0," * 20 + b'"' + b"x" * 10_000 + b'"]'
    assert not jb._within_budget(raw, budget)
    assert sum(sizes) <= 64
    assert _outcome(check_json_container_budget, raw, budget) == _outcome(
        _check_token_by_token, raw, budget
    )


def test_the_pre_scan_stops_at_the_first_chunk_past_the_depth_limit(monkeypatch):
    """Too deep in the first chunk: no later chunk is examined (review)."""
    import abicheck.storage.json_budget as jb

    seen: list[int] = []
    real = jb.Counter

    def counting(words):
        seen.append(1)
        return real(words)

    monkeypatch.setattr(jb, "_FAST_PATH_CHUNK", 1 << 13)
    monkeypatch.setattr(jb, "Counter", counting)
    deep = DEFAULT_MAX_JSON_NESTING_DEPTH + 1
    raw = b"[" * deep + b",".join([b'"s"'] * 50_000) + b"]" * deep
    assert not jb._within_budget(raw, 10**9)
    assert len(seen) == 1
    with pytest.raises(JsonNestingTooDeepError):
        check_json_container_budget(raw, 10**9)
