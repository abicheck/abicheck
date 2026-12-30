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

from collections.abc import Iterable
from typing import NamedTuple

from ...model.specialization_nesting import self_nesting

__all__ = ["MAX_SELF_NESTING", "CompletedNames", "followed_names"]


class CompletedNames(NamedTuple):
    """The specializations one frontend's document of a header set has complete,
    for another frontend to ask its compiler for instead of searching."""

    #: Those a completion pass added: a plain parse leaves them incomplete.
    added: tuple[str, ...]
    complete: tuple[str, ...]


#: ``vector<vector<int>>`` is ordinary; a third level that no header wrote is
#: the chain above.
MAX_SELF_NESTING = 2


def followed_names(names: Iterable[str], *, first_parse: bool) -> list[str]:
    """The *names* to complete; *first_parse* says the headers gave them."""
    return [n for n in names if first_parse or self_nesting(n) <= MAX_SELF_NESTING]
