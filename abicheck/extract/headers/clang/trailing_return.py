# SPDX-License-Identifier: Apache-2.0
"""Where a trailing return type starts in Clang's text of a function type."""

from __future__ import annotations

from abicheck.model.identity_literals import quoted_literal_spans

__all__ = ["literal_end_at", "trailing_return_arrow_end"]


def literal_end_at(literal_spans: list[tuple[int, int]], i: int) -> int | None:
    """The end index of a quoted-literal span in *literal_spans* starting
    exactly at *i*, or ``None``. A quoted C++ string/char literal is opaque
    data, not declarator structure -- a literal like ``"("`` legitimately
    contains an unbalanced paren character that isn't a real group boundary
    (confirmed by direct compilation: ``template<class T> decltype("(")
    f(T);``'s qualType is ``'decltype("(") (T)'``, whose bracket-depth scan
    below, without this skip, never sees its counting return to zero and
    swallows the real trailing ``(T)`` parameter-list group along with it --
    CodeRabbit review, PR #943, on a later round).
    """
    for start, end in literal_spans:
        if start == i:
            return end
        if start > i:
            break
    return None


def trailing_return_arrow_end(s: str) -> int | None:
    """Index just past a top-level ``->`` in *s* (paren depth 0 AND
    bracket depth 0), or ``None``. The first arrow at this depth belongs
    to the function being parsed. A returned callable can spell another
    arrow at the same depth, as in ``auto () -> auto (*)(int) -> int``.
    Parenthesized expressions and quoted literals may also contain arrows.

    Bracket depth is only ever tracked while paren depth is ALSO zero, for
    the identical reason :func:`_top_level_paren_spans` tracks the two
    together -- confirmed by direct compilation that a parameter whose
    dependent type contains a paren-wrapped relational operator, e.g.
    ``auto f(std::enable_if_t<(sizeof(T) < 4), int>) -> T;``'s qualType
    ``"auto (std::enable_if_t<(sizeof(T) < 4), int>) -> T"``, left the
    OLD version's bracket counter stuck above zero for the rest of the
    string (the relational ``<`` reached with bracket already 1 from
    ``enable_if_t<``, with only one real ``>`` left to close it), so the
    real trailing ``-> T`` was never found at all -- the identical
    corruption CodeRabbit's review found in the sibling paren-span
    scanner, here for the arrow search instead (PR #943, on a later
    round).
    """
    literal_spans = quoted_literal_spans(s)
    bracket = 0
    paren = 0
    i = 0
    n = len(s)
    while i < n:
        literal_end = literal_end_at(literal_spans, i)
        if literal_end is not None:
            i = literal_end
            continue
        ch = s[i]
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif paren == 0:
            if ch in "<[":
                bracket += 1
            elif ch in ">]":
                bracket = max(0, bracket - 1)
            elif ch == "-" and i + 1 < n and s[i + 1] == ">" and bracket == 0:
                return i + 2
        i += 1
    return None
