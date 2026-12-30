"""`index_out_of_line_inline` blanks literals once per file.

Oracle: the previous algorithm, which blanked the whole source again for
each matched declaration. Random sources mix inline qualified members with
string and character literals holding the commas and parentheses the
blanking exists to hide; both must give the same index.
"""

from __future__ import annotations

import random

import pytest
from hypothesis import given, strategies as st

from abicheck.extract.headers.castxml import out_of_line_inline as ool
from abicheck.extract.headers.cxx_literal_scan import blank_cxx_literals


def _reference(text: str) -> ool.Index:
    source = ool._strip_comments(text)
    index: ool.Index = {}
    for kw in ool._INLINE_KEYWORD_RE.finditer(source):
        end = len(source)
        for stop in ("{", ";"):
            pos = source.find(stop, kw.end())
            if pos != -1:
                end = min(end, pos)
        m = ool._QUALIFIED_MEMBER_RE.search(source, kw.end(), end)
        if m is None:
            continue
        arity = ool._arity(blank_cxx_literals(source), m.end() - 1)
        if arity is None:
            continue
        key = (m.group(1), ool._normalize_member(m.group(2)))
        index.setdefault(key, set()).add(arity)
    return index


_PARAMS = [
    "",
    "void",
    "int a",
    "int a, int b",
    'const char* s = "a,b)"',
    "char c = ','",
]


def _source(rng: random.Random) -> str:
    parts = []
    for _ in range(rng.randint(1, 8)):
        params = ", ".join(rng.sample(_PARAMS, rng.randint(1, 2))).strip(", ")
        member = rng.choice(["f", "g", "operator()", "~C"])
        parts.append(
            rng.choice(
                [
                    f"inline void C::{member}({params}) {{}}\n",
                    f"inline int D::{member}({params});\n",
                    f'const char* s{len(parts)} = "inline C::f(a,b)";\n',
                    f"// inline C::{member}(int, int)\n",
                ]
            )
        )
    return "".join(parts)


@pytest.mark.parametrize("seed", range(60))
def test_blanking_once_gives_the_per_match_index(seed) -> None:
    text = _source(random.Random(seed))
    assert ool.index_out_of_line_inline(text) == _reference(text)


@given(st.text("ab([{)]}<>, ", max_size=30), st.integers(0, 29))
def test_matching_close_reads_every_bracket(text: str, start: int) -> None:
    """Against a character walk: any bracket kind opens and closes a level."""
    depth, expected = 0, None
    for position, char in enumerate(text):
        if position < start or char not in "([{)]}":
            continue
        depth += 1 if char in "([{" else -1
        if char in ")]}" and depth == 0:
            expected = position
            break
    assert ool._matching_close(text, start) == expected
