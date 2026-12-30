# SPDX-License-Identifier: Apache-2.0
"""Which newly named specializations a completion pass may follow.

Completing a class can name another one, so the frontends repeat the pass. Some
templates never stop: ``future<T>::then`` returns ``future<future<T>>``, whose
completion names ``future<future<future<T>>>``. Each round then costs a compiler
run over every header and adds types no header and no client spells, until the
round limit ends it at an arbitrary depth.

A name the headers' own parse gave is always followed. One that only a completed
class gave is followed while no template sits inside its own arguments more than
:data:`MAX_SELF_NESTING` levels deep.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from typing import NamedTuple

__all__ = ["MAX_SELF_NESTING", "CompletedNames", "followed_names", "self_nesting"]


class CompletedNames(NamedTuple):
    """The specializations one frontend's document of a header set has complete,
    for another frontend to ask its compiler for instead of searching."""

    #: Those a completion pass added: a plain parse leaves them incomplete.
    added: tuple[str, ...]
    complete: tuple[str, ...]


#: ``vector<vector<int>>`` is ordinary; a third level that no header wrote is
#: the chain above.
MAX_SELF_NESTING = 2

#: A template name with its opening bracket, or one bracket. ``->`` and a
#: comparison inside parentheses open and close nothing.
_TOKEN = re.compile(r"([\w:~]+)\s*<(?![<=])|->|[<>()]")


def self_nesting(spelling: str) -> int:
    """How often one template occurs on a single nesting path of *spelling*.

    Told apart by unqualified name: one spelling can leave out the inline
    namespace the other writes (``v1::future<future<int>>``)."""
    path: list[str] = []
    open_: Counter[str] = Counter()
    deepest = 0
    for token in _TOKEN.finditer(spelling):
        text, name = token[0], token[1]
        if name or text == "(":
            path.append(name.rpartition(":")[2] if name else text)
            open_[path[-1]] += 1
            if name:
                deepest = max(deepest, open_[path[-1]])
        elif text == ")":
            while path:
                closed = path.pop()
                open_[closed] -= 1
                if closed == "(":
                    break
        elif text == ">" and path and path[-1] != "(":
            open_[path.pop()] -= 1
    return deepest


def followed_names(names: Iterable[str], *, first_parse: bool) -> list[str]:
    """The *names* to complete; *first_parse* says the headers gave them."""
    return [n for n in names if first_parse or self_nesting(n) <= MAX_SELF_NESTING]
