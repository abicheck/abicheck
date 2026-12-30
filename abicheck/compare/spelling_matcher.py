# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Which spellings of a vocabulary occur in a text, as whole type tokens.

The matching itself: a pure function of a vocabulary and a text. What is kept
between calls, and who pays for it, belong to the sibling
:mod:`~abicheck.compare.spelling_match_cache` and
:mod:`~abicheck.compare.spelling_pattern_registry`.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Collection
from sys import getsizeof

__all__ = ["BOUNDARY_CHARS", "SpellingMatch", "SpellingMatcher", "WORD_TOKEN_RE"]

#: The characters, besides ASCII letters and digits, that continue a token.
BOUNDARY_CHARS = "_:"

_TOKEN_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789" + BOUNDARY_CHARS
)

#: One maximal C identifier-character run; the tokenizer behind both this
#: module's matcher and ``finding_redundancy``'s root-type index.
WORD_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


class SpellingMatch:
    """One matched spelling: its text and its span in the subject string.

    A drop-in read of the :class:`re.Match` API the matcher's callers
    actually use (``group()``, ``start()``, ``end()``) -- and nothing else,
    on purpose. Immutable and slotted, so a cached result cannot be mutated
    by one reader and observed changed by the next, and retains no
    reference to the subject string or the matcher.

    The immutability is **enforced**, not merely advertised. ``__slots__``
    alone only bounds *which* attributes exist; it does not stop
    ``match._text = ...``, and because a cached result tuple is handed to
    every subsequent reader of the same key, one such assignment silently
    changes what the next consumer sees. That is the sharing invariant this
    module's own docstring promises, so it is closed here rather than left
    to convention.
    """

    __slots__ = ("_end", "_start", "_text")

    # Bare annotations, not assignments: they declare the slots' types for
    # mypy (which cannot see through the ``object.__setattr__`` the
    # read-only ``__setattr__`` below forces ``__init__`` to use) without
    # creating class attributes that would collide with ``__slots__``.
    _text: str
    _start: int
    _end: int

    def __init__(self, text: str, start: int, end: int) -> None:
        object.__setattr__(self, "_text", text)
        object.__setattr__(self, "_start", start)
        object.__setattr__(self, "_end", end)

    def __setattr__(self, name: str, value: object) -> None:  # noqa: ARG002 -- object.__setattr__ override signature
        raise AttributeError(
            f"SpellingMatch is immutable; cannot set {name!r}. "
            "Results are shared between every reader of a cached key."
        )

    def __delattr__(self, name: str) -> None:
        raise AttributeError(
            f"SpellingMatch is immutable; cannot delete {name!r}. "
            "Results are shared between every reader of a cached key."
        )

    def group(self, index: int = 0) -> str:
        if index != 0:
            raise IndexError("no such group")
        return self._text

    def start(self, index: int = 0) -> int:
        if index != 0:
            raise IndexError("no such group")
        return self._start

    def end(self, index: int = 0) -> int:
        if index != 0:
            raise IndexError("no such group")
        return self._end

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SpellingMatch):
            return NotImplemented
        return (self._text, self._start, self._end) == (
            other._text,
            other._start,
            other._end,
        )

    def __hash__(self) -> int:
        return hash((self._text, self._start, self._end))

    def __repr__(self) -> str:
        return f"SpellingMatch({self._text!r}, {self._start}, {self._end})"


class SpellingMatcher:
    """Finds every whole-token occurrence of a vocabulary's spellings.

    An occurrence is a spelling at ``text[i:e]`` where neither ``text[i - 1]``
    nor ``text[e]`` continues a token; either end of the text is a boundary.

    **How one position is answered.** The spellings are kept sorted. Of the
    spellings not greater than the text's tail, let ``p`` be the greatest.
    Every spelling ``w`` that is a prefix of the tail satisfies
    ``w <= p <= tail``, and every string between ``w`` and a string starting
    with ``w`` starts with ``w`` as well, so ``w`` is a prefix of ``p``. The
    spellings to test are therefore ``p`` and the vocabulary's own prefixes of
    ``p``: a chain linked once, at construction. A position costs one binary
    search plus that chain, and construction one sort plus one pass.

    A regular expression over the same vocabulary did the same job, but
    compiling it was the dominant cost for a vocabulary asked about only a few
    texts (GDAL's debug info: ~40 s of a ~350 s comparison).
    """

    __slots__ = (
        "__weakref__",
        "_firsts",
        "_longest",
        "_prefix_of",
        "_starts",
        "_words",
        "retained_bytes",
    )

    def __init__(self, spellings: Collection[str]) -> None:
        # An empty spelling names no token.
        words = sorted(set(spellings) - {""})
        # `_prefix_of[k]`: the longest other spelling that is a prefix of
        # `words[k]`, or -1. In sorted order the open prefixes form a stack.
        prefix_of: list[int] = []
        firsts: set[str] = set()
        odd_starts: set[str] = set()
        open_prefix = -1
        for k, word in enumerate(words):
            while open_prefix >= 0 and (
                word[: len(words[open_prefix])] != words[open_prefix]
            ):
                open_prefix = prefix_of[open_prefix]
            prefix_of.append(open_prefix)
            open_prefix = k
            run = WORD_TOKEN_RE.match(word)
            if run is None:
                odd_starts.add(word[0])
            else:
                firsts.add(run.group())
        self._words = words
        self._prefix_of = prefix_of
        self._longest = max(map(len, words), default=0)
        # A matched spelling's leading word run is a maximal run of the text
        # too (the boundaries see to it), so a run no spelling starts with
        # needs no search.
        self._firsts = firsts | odd_starts
        odd = "|".join(map(re.escape, sorted(odd_starts)))
        run_or_odd = f"{WORD_TOKEN_RE.pattern}|{odd}" if odd else WORD_TOKEN_RE.pattern
        self._starts = re.compile(rf"(?<![A-Za-z0-9{BOUNDARY_CHARS}])(?:{run_or_odd})")
        # Use the running interpreter's object and container sizes. Counting
        # a shared spelling or prefix twice is safe for the retention budget.
        self.retained_bytes = (
            getsizeof(self)
            + getsizeof(words)
            + getsizeof(prefix_of)
            + getsizeof(self._firsts)
            + getsizeof(self._starts)
            + getsizeof(self._starts.pattern)
            + getsizeof(self._longest)
            + getsizeof(-1)
            + getsizeof(0)
            + sum(map(getsizeof, words))
            + sum(map(getsizeof, self._firsts))
            + sum(getsizeof(prefix) for prefix in prefix_of if prefix >= 0)
        )

    def occurrences(self, text: str) -> list[SpellingMatch]:
        """Every occurrence in *text*, by start and then longest first."""
        found: list[SpellingMatch] = []
        words, prefix_of, firsts = self._words, self._prefix_of, self._firsts
        end_of_text = len(text)
        for start in self._starts.finditer(text):
            if start.group() not in firsts:
                continue
            i = start.start()
            k = bisect_right(words, text[i : i + self._longest]) - 1
            while k >= 0:
                word = words[k]
                if text.startswith(word, i):
                    end = i + len(word)
                    if end == end_of_text or text[end] not in _TOKEN_CHARS:
                        found.append(SpellingMatch(word, i, end))
                k = prefix_of[k]
        return found
