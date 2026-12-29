# SPDX-License-Identifier: Apache-2.0
"""An observed build delta with a condition for its deployment impact."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, order=True)
class ConditionalFinding:
    check: str
    component: str
    subject: str
    old: str
    new: str
    break_condition: str
    required_fact: str
    level: str
    outcome: str = "conditional"


def observation(
    check: str,
    component: str,
    subject: str,
    old: str,
    new: str,
    condition: str,
    fact: str,
    *,
    level: str = "L0",
) -> ConditionalFinding:
    return ConditionalFinding(
        check, component, subject, old, new, condition, fact, level
    )
