"""The edits that pairs are made of: each one change of a ``Release``.

``EDITS`` is in the order in which two of them apply. An edit raises ``Gone``
when the declaration it changes is not there any more. Its classes are those of
``abiforge.model.edit_model``; a class has more than one edit where a release
often makes it twice.

``shows`` is what a report of the edit must name, whatever else the release did:
kinds of finding, any of them, on one of the entities. It says what the edit is,
not what a checker answers: a retyped member is a changed type of that member,
or the member gone and another there.
"""

from __future__ import annotations

from functools import cache

from abiforge.model.pairs.base import BASE
from abiforge.model.pairs.changes import Edit
from abiforge.model.pairs.edits_calls import CALLS
from abiforge.model.pairs.edits_more import MORE
from abiforge.model.pairs.edits_names import NAMES
from abiforge.model.pairs.edits_types import TYPES
from abiforge.model.pairs.release import Gone, Release

EDITS: tuple[Edit, ...] = (*TYPES, *CALLS, *NAMES, *MORE)
BY_NAME: dict[str, Edit] = {e.name: e for e in EDITS}


@cache
def _alone(name: str) -> Release:
    return BY_NAME[name].apply(BASE)


def together(first: Edit, second: Edit) -> Release:
    """The release that makes both. ``Gone`` when it does not hold two edits:
    the second needs what the first removed, or overwrites what it wrote."""
    one, two = _alone(first.name), None
    if not second.after:
        two = _alone(second.name)
    both = second.apply(one)
    if both in (one, two, BASE):
        raise Gone(f"{first.name} is not in {second.name}")
    return both
