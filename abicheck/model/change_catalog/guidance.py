# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""What to do about each ``ChangeKind``: consumer step and maintainer remedy.

``ChangeKindMeta.impact`` says why a change matters. This table says what to do
about it, for the two people who can act (ADR-099):

* the **consumer**, as a :class:`ConsumerAction` -- the step a finding of this
  kind asks for when it is graded as a break or a risk;
* the **maintainer**, as one imperative sentence.

Every ``ChangeKind`` has exactly one row. The rows live in ``guidance_symbols``,
``guidance_types``, ``guidance_platform``, ``guidance_build`` and
``guidance_source``, grouped so kinds with the same remedy share its text.
How a finding's own grading selects between them is a policy question, owned by
``policy/explanation.py``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from types import MappingProxyType

from .guidance_build import ROWS as _BUILD
from .guidance_platform import ROWS as _PLATFORM
from .guidance_row import ConsumerAction, Guidance, GuidanceRow
from .guidance_source import ROWS as _SOURCE
from .guidance_symbols import ROWS as _SYMBOLS
from .guidance_types import ROWS as _TYPES

__all__ = ["GUIDANCE", "ConsumerAction", "Guidance", "build_guidance"]


def build_guidance(rows: Iterable[GuidanceRow]) -> Mapping[str, Guidance]:
    """Flatten grouped *rows* into ``kind -> Guidance``; a duplicate is an error."""
    table: dict[str, Guidance] = {}
    for consumer, maintainer, kinds in rows:
        entry = Guidance(consumer, maintainer)
        for kind in kinds:
            if kind in table:
                raise ValueError(f"{kind!r} has more than one guidance row")
            table[kind] = entry
    return MappingProxyType(table)


GUIDANCE: Mapping[str, Guidance] = build_guidance(
    (*_SYMBOLS, *_TYPES, *_PLATFORM, *_BUILD, *_SOURCE)
)
