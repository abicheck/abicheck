# SPDX-License-Identifier: Apache-2.0
"""Whether a parameter list was reordered, asked of two declarations."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from .parameter_facts import swapped_positions

if TYPE_CHECKING:
    from ..model import Param

__all__ = ["reordered"]


def reordered(before: Sequence[Param], after: Sequence[Param]) -> bool:
    """Whether a caller's values reach other parameters of the same types."""
    return bool(
        swapped_positions(
            [p.type for p in before],
            [p.name for p in before],
            [p.type for p in after],
            [p.name for p in after],
        )
    )
