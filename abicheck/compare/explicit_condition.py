# SPDX-License-Identifier: Apache-2.0
"""Which implicit conversions an edited ``explicit`` specifier still allows.

The specifier of a declaration comes with its template parameters spelled by
position. One that a macro holds has the names its header gives them, and the
macro is the only record of it: no header reader sees through the expansion.
"""

from __future__ import annotations

import re

from ..model.concept_constraint import written_bound_implies

__all__ = ["explicit_conditions_kept", "only_loosened"]

_SPECIFIER = re.compile(r"explicit(?: \( (?P<condition>.*) \))?")
_OPERAND = re.compile(r"\b(sizeof|alignof)\s*\(\s*([A-Za-z_]\w*)\s*\)")


def only_loosened(prior: str, current: str) -> bool:
    """Whether condition *current* is true for no argument *prior* was false for."""
    return (
        prior == "true" or current == "false" or written_bound_implies(current, prior)
    )


def _condition(tokens: tuple[str, ...]) -> str | None:
    if not tokens:
        return "false"
    match = _SPECIFIER.fullmatch(" ".join(tokens))
    return None if match is None else match["condition"] or "true"


def explicit_conditions_kept(old: tuple[str, ...], new: tuple[str, ...]) -> bool | None:
    """Whether every implicit conversion that the macro text *old* allowed is
    allowed by *new*; ``None`` unless one of them states a condition."""
    before, after = _condition(old), _condition(new)
    if before is None or after is None or not "".join((*old, *new)).count("("):
        return None
    names = dict.fromkeys(m[2] for m in _OPERAND.finditer(f"{before} {after}"))
    places = {name: f"type-param-{index}" for index, name in enumerate(names)}

    def placed(text: str) -> str:
        return _OPERAND.sub(lambda m: f"{m[1]}({places[m[2]]})", text)

    return only_loosened(placed(before), placed(after))
