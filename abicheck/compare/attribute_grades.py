# SPDX-License-Identifier: Apache-2.0
"""The grade of a gained or lost declaration attribute that forbids a call.

``unavailable`` and ``error`` make every use of a function an error, so a
rebuilt caller is rejected whatever else changed. A built caller keeps working:
the symbol is untouched. Any other attribute keeps its kind's own grade.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..model.cc_attributes import UNAVAILABLE_ATTRIBUTE
from ..model.change_catalog.registry import Verdict

__all__ = ["gained_grade", "lost_grade"]


def gained_grade(gained: Sequence[str]) -> Verdict | None:
    return Verdict.API_BREAK if UNAVAILABLE_ATTRIBUTE in gained else None


def lost_grade(lost: Sequence[str]) -> Verdict | None:
    """No caller relied on the rejection, so losing it alone is compatible."""
    return Verdict.COMPATIBLE if list(lost) == [UNAVAILABLE_ATTRIBUTE] else None
