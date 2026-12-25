# SPDX-License-Identifier: Apache-2.0
"""Which implicit conversions an edited ``explicit`` specifier still allows.

The specifier of a declaration comes with its template parameters spelled by
position. One that a macro holds has the names its header gives them, and the
macro is the only record of it: no header reader sees through the expansion.
"""

from __future__ import annotations

from ..model.concept_constraint import written_bound_implies

__all__ = ["explicit_conditions_kept", "only_loosened"]

_SIZES = frozenset({"sizeof", "alignof"})


def only_loosened(prior: str, current: str) -> bool:
    """Whether condition *current* is true for no argument *prior* was false for."""
    return (
        prior == "true" or current == "false" or written_bound_implies(current, prior)
    )


def _condition(tokens: tuple[str, ...]) -> tuple[str, ...] | None:
    """The tokens of the condition, or ``None`` for text that is no specifier."""
    if not tokens:
        return ("false",)
    if tokens == ("explicit",):
        return ("true",)
    if tokens[:2] == ("explicit", "(") and tokens[-1] == ")":
        return tokens[2:-1]
    return None


def explicit_conditions_kept(old: tuple[str, ...], new: tuple[str, ...]) -> bool | None:
    """Whether every implicit conversion that the macro text *old* allowed is
    allowed by *new*; ``None`` unless one of them states a condition."""
    before, after = _condition(old), _condition(new)
    if before is None or after is None or max(len(old), len(new)) < 2:
        return None
    places: dict[str, str] = {}

    def placed(tokens: tuple[str, ...]) -> str:
        """The condition with the operand of each ``sizeof`` by position."""
        out = list(tokens)
        for at in range(len(out) - 3):
            if out[at] in _SIZES and (out[at + 1], out[at + 3]) == ("(", ")"):
                place = places.setdefault(out[at + 2], f"type-param-{len(places)}")
                out[at : at + 4] = [f"{out[at]}({place})", "", "", ""]
        return " ".join(filter(None, out))

    return only_loosened(placed(before), placed(after))
