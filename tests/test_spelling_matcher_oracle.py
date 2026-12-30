# SPDX-License-Identifier: Apache-2.0
"""``SpellingMatcher`` finds exactly the whole-token occurrences there are.

Two oracles, neither using the matcher's own structure: a brute-force check of
every spelling at every offset, and one bounded regular expression per
spelling. The boundary class is written out here rather than imported.
"""

from __future__ import annotations

import random
import re

import pytest
from hypothesis import given, settings, strategies as st

from abicheck.compare.spelling_matcher import SpellingMatcher
from abicheck.compare.spelling_pattern import (
    _build_spelling_pattern,
    finditer_allow_nested,
)

_TOKEN = "A-Za-z0-9_:"

_ATOMS = [
    "std", "dal", "v1", "Table", "Foo", "int", "vector", "string", "Node",
    "A", "x", "const", "*", "&", "<", ">", ",", " ", "::", ":", "(", ")",
    "_", "1", "[", "]", "\\", ".", "$", "^", "\x00", "\U0010ffff", "é",
]  # fmt: skip


def _brute_force(vocab, text):
    def token(i):
        return 0 <= i < len(text) and re.fullmatch(f"[{_TOKEN}]", text[i]) is not None

    found = [
        (i, i + len(w), w)
        for w in vocab
        for i in range(len(text) - len(w) + 1)
        if w
        and text[i : i + len(w)] == w
        and not token(i - 1)
        and not token(i + len(w))
    ]
    return sorted(found, key=lambda s: (s[0], -s[1]))


def _one_regex_per_spelling(vocab, text):
    found = [
        (m.start(), m.start() + len(w), w)
        for w in vocab
        for m in re.finditer(f"(?<![{_TOKEN}])(?={re.escape(w)}(?![{_TOKEN}]))", text)
    ]
    return sorted(found, key=lambda s: (s[0], -s[1]))


def _found(vocab, text):
    matches = finditer_allow_nested(_build_spelling_pattern(vocab), text)
    return [(m.start(), m.end(), m.group()) for m in matches]


_atom_text = st.lists(st.sampled_from(_ATOMS), max_size=6).map("".join)


@settings(max_examples=500, deadline=None)
@given(
    vocab=st.sets(_atom_text.filter(bool), min_size=1, max_size=14),
    extra=st.lists(_atom_text, max_size=5),
    data=st.data(),
)
def test_matches_both_oracles(vocab, extra, data) -> None:
    pieces = st.sampled_from(sorted(vocab) + _ATOMS)
    texts = [data.draw(st.lists(pieces, max_size=10).map("".join)) for _ in range(4)]
    for text in texts + extra:
        expected = _brute_force(vocab, text)
        assert _one_regex_per_spelling(vocab, text) == expected
        assert _found(vocab, text) == expected, (sorted(vocab), text)


def test_randomized_realistic_vocabularies() -> None:
    rng = random.Random(20260923)
    ns = ["oneapi::dal", "daal::algorithms", "std", "dal::backend"]
    names = ["Table", "Params", "Result", "Input", "descriptor", "NumericTable"]
    args = ["float", "double", "std::int64_t", "method::dense", "Params<float>"]
    hits = 0
    for _ in range(40):
        vocab = set()
        for _ in range(rng.randint(1, 200)):
            s = f"{rng.choice(ns)}::{rng.choice(names)}{rng.randint(0, 3)}"
            vocab.add(s)
            if rng.random() < 0.5:
                vocab.add(f"{s}<{', '.join(rng.choices(args, k=rng.randint(1, 2)))}>")
        for _ in range(30):
            text = (
                rng.choice(["const ", "", "std::shared_ptr<"])
                + rng.choice(sorted(vocab))
                + rng.choice([" &", ">", "*", "", "x"])
            )
            expected = _one_regex_per_spelling(vocab, text)
            hits += len(expected)
            assert _found(vocab, text) == expected
    assert hits > 500


@pytest.mark.parametrize("depth", [60, 200, 1000])
def test_deep_nesting(depth: int) -> None:
    vocab, s = set(), "A"
    for _ in range(depth):
        vocab.add(s)
        s = "A<" + s + ">"
    for text in ["A<A<A>>", "x A<A> y"]:
        assert _found(vocab, text) == _brute_force(vocab, text)
    # Every nested spelling, whole and inside the longest one.
    longest = max(vocab, key=len)
    assert {g for _s, _e, g in _found(vocab, longest)} == vocab


def test_the_vocabulary_order_and_duplicates_do_not_matter() -> None:
    vocab = ["b::X", "a::Y", "a::Y<int>", "c", "c"]
    text = "a::Y<int> b::X c"
    assert (
        _found(vocab, text)
        == _found(vocab[::-1], text)
        == _brute_force(set(vocab), text)
    )


def test_an_empty_vocabulary_has_no_matcher() -> None:
    assert _build_spelling_pattern([]) is None
    assert _build_spelling_pattern([""]) is None


def test_more_spellings_are_charged_as_more_bytes() -> None:
    small, large = (
        SpellingMatcher(["Foo"]),
        SpellingMatcher([f"F{i}" for i in range(99)]),
    )
    assert (
        large.retained_bytes
        > small.retained_bytes + sum(len(f"F{i}") for i in range(99)) - 3
    )
