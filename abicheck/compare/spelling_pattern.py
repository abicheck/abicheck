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

"""Matching a whole vocabulary of type spellings against one type string.

The ``compare``-owned matcher half of ``type_reachability_spelling.py``: which
of these spellings occur here, as whole type tokens, including one nested
inside another. Pure -- no scan state, no snapshot -- which is what lets the
reuse in the sibling :mod:`abicheck.compare.spelling_match_cache` be safe at
all. ``type_reachability_spelling`` re-exports these by value.

:data:`BOUNDARY_CHARS` is shared with the single-name manual check in
``tests/_type_token_oracle.py``, the independent oracle this matcher is
checked against, so the two cannot silently drift apart.
"""

from __future__ import annotations

from collections.abc import Collection

from .spelling_match_cache import VOCABULARY_CACHE, matches_for
from .spelling_matcher import (
    BOUNDARY_CHARS as BOUNDARY_CHARS,
    WORD_TOKEN_RE as WORD_TOKEN_RE,
    SpellingMatch,
    SpellingMatcher as SpellingMatcher,
)

__all__ = [
    "BOUNDARY_CHARS",
    "SpellingMatcher",
    "WORD_TOKEN_RE",
    "compile_spelling_pattern",
    "finditer_allow_nested",
    "spelling_matches",
]


def compile_spelling_pattern(spellings: Collection[str]) -> SpellingMatcher | None:
    """The shared matcher for *spellings*, or ``None`` when there are none."""
    return VOCABULARY_CACHE.get_or_compile(spellings, _build_spelling_pattern)


def _build_spelling_pattern(spellings: Collection[str]) -> SpellingMatcher | None:
    """The uncached build :func:`compile_spelling_pattern` memoizes."""
    return SpellingMatcher(spellings) if any(spellings) else None


def spelling_matches(pattern: SpellingMatcher, text: str) -> tuple[SpellingMatch, ...]:
    """:func:`finditer_allow_nested`'s result, reused from a bounded cache.

    The matching itself is unchanged -- this is purely reuse of a *lexical*
    result (which registered spellings occur as whole type tokens in this
    text), which is a pure function of the vocabulary and the text. The
    scan's own state updates still run over every reused match exactly as
    they would over a freshly computed one, because the
    same text reached directly, through one typedef, and through another
    typedef contributes different alias/provenance evidence; only the
    matching is skipped, never the consumption of its result. See
    :mod:`abicheck.type_reachability_match_cache` for the cache's bounds
    and for why an oversized input bypasses it rather than evicting the
    working set to make room.
    """
    return matches_for(
        pattern,
        text,
        0,
        len(text),
        lambda: finditer_allow_nested(pattern, text),
    )


def finditer_allow_nested(pattern: SpellingMatcher, text: str) -> list[SpellingMatch]:
    """Every whole-token occurrence of a registered spelling in *text*,
    uncached: one nested inside another match (``std::string`` inside
    ``std::vector<std::string>``) and a shorter one sharing its start (``Foo``
    inside ``Foo<int>``) included. In ``(start, -end)`` order.
    """
    return pattern.occurrences(text)
