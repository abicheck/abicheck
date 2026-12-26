# SPDX-License-Identifier: Apache-2.0
"""Attributes that only make the compiler of a caller warn.

``warn_unused_result`` and ``nodiscard``, ``format`` and ``sentinel`` are
checked against a call and change neither its meaning nor its code. Without
one the same call compiles with a warning less, so its loss reaches no client.
Every other contract attribute (``pure``, ``malloc``, ``nonnull``, ...) also
tells the optimizer something, and ``format_arg`` belongs to the checks of
another call.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from ..model.cc_attributes import UNAVAILABLE_ATTRIBUTE
from ..model.change_catalog.registry import Verdict

if TYPE_CHECKING:
    from ..model.change import Change

__all__ = ["grade_lost_attributes"]

#: ``unavailable`` rejected every call, so no caller relied on it.
_DIAGNOSTIC_ONLY = frozenset(
    {"warn_unused_result", "nodiscard", "format", "sentinel", UNAVAILABLE_ATTRIBUTE}
)


def grade_lost_attributes(change: Change, lost: Iterable[str]) -> Change:
    """*change*, compatible when each *lost* attribute only made calls warn."""
    if {token.partition("(")[0].strip("_") for token in lost} <= _DIAGNOSTIC_ONLY:
        change.effective_verdict = Verdict.COMPATIBLE
        change.modulation_rule = "func_contract_attribute_removed.diagnostic_only"
        change.modulation_reason = (
            "The attribute only made the compiler check calls; without it the "
            "same calls compile to the same code."
        )
    return change
