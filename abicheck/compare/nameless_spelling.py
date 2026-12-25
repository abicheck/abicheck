# SPDX-License-Identifier: Apache-2.0
"""Read the text a producer wrote where a type has no name."""

from __future__ import annotations

import re

from ..diff_helpers import unplaced_unnamed
from ..model.aggregate_spelling import parse_aggregate
from ..model.entities import EmbeddedAggregate
from ..model.execution_cache import memoized

_PLACEHOLDER = re.compile(r"<(?:anon|enum|unnamed|anonymous)|\((?:unnamed|anonymous)")
_PLACEHOLDER_TEXT = re.compile(
    r"<(?:anon|enum|unnamed|anonymous)[^<>]*>|\((?:unnamed|anonymous)[^()]*\)"
)
_BOUND = re.compile(r"\[\w*\]")
DECLARATOR = re.compile(r"\[\w*\]|[*&]")
_KIND = re.compile(r"\b(?:struct|union|enum)\b")
QUALIFIER = re.compile(r"\b(?:const|volatile)\b")


@memoized(maxsize=65536)
def is_nameless(spelling: str) -> bool:
    """Whether a producer had no name for the type it spelled."""
    return not re.search(r"\w", _BOUND.sub("", spelling)) or bool(
        _PLACEHOLDER.search(spelling)
    )


def declarator_of(spelling: str) -> str:
    """The array, pointer and reference parts *spelling* ends in."""
    located = re.sub(r"\((?:unnamed|anonymous)[^()]*\)", "", spelling)
    return "".join(DECLARATOR.findall(located))


def same_unread_type(was: str, now: str) -> bool:
    """Whether both can be one unnamed type of which a side kept no members."""
    old, new = parse_aggregate(was), parse_aggregate(now)
    if old is not None and new is not None:
        return False
    if (old is None and not is_nameless(was)) or (new is None and not is_nameless(now)):
        return False
    kinds = {k for text in (was, now) if (k := _kind_of(text)) is not None}
    return (
        len(kinds) <= 1
        and _other_words(was, old) == _other_words(now, new)
        and _around(was, old) == _around(now, new)
    )


def _kind_of(spelling: str) -> str | None:
    found = _KIND.search(spelling)
    return found[0] if found else None


def _other_words(
    spelling: str, read: tuple[EmbeddedAggregate, str] | None
) -> list[str]:
    """``Box`` in ``Box<(unnamed struct:a.h#1)>``: that is not the unnamed type."""
    if read is not None:
        return []
    bare = _PLACEHOLDER_TEXT.sub("", unplaced_unnamed(spelling))
    return re.findall(r"\w+", QUALIFIER.sub("", _KIND.sub("", _BOUND.sub("", bare))))


def _around(spelling: str, read: tuple[EmbeddedAggregate, str] | None) -> str:
    return declarator_of(spelling) if read is None else read[1]
