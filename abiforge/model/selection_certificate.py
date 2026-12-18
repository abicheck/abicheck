# SPDX-License-Identifier: Apache-2.0
"""Finite unit-cost covers of directed Row transitions.

A cover supplies an upper bound. If k required observations have pairwise
disjoint candidate sets, any cover needs at least k transitions. This simple
lower bound need not be tight for arbitrary set-cover instances.
"""

from __future__ import annotations

from functools import cache
from itertools import combinations
from typing import Any

from abiforge.model.array_address import State, Transition

Targets = dict[str, set[Transition]]


def state(value: Any) -> State:
    # JSON false and 0 compare equal in Python but encode different axes.
    if not (
        isinstance(value, (tuple, list))
        and len(value) == 3
        and type(value[0]) is bool
        and type(value[1]) is bool
        and type(value[2]) is int
    ):
        raise ValueError("malformed Row state")
    return value[0], value[1], value[2]


def propose(targets: Targets) -> dict[str, Any]:
    """Branch only on transitions satisfying a remaining obligation."""
    if not targets or not all(targets.values()):
        raise ValueError("unobserved obligation")

    @cache
    def cover(remaining: frozenset[str]) -> tuple[Transition, ...]:
        if not remaining:
            return ()
        pivot = min(remaining, key=lambda k: (len(targets[k]), k))
        choices = []
        for pair in targets[pivot]:
            rest = frozenset(k for k in remaining if pair not in targets[k])
            choices.append(tuple(sorted((pair, *cover(rest)))))
        return min(choices, key=lambda rows: (len(rows), rows))

    selected = cover(frozenset(targets))
    for packing in combinations(sorted(targets), len(selected)):
        if all(targets[a].isdisjoint(targets[b]) for a, b in combinations(packing, 2)):
            return {
                "minimum": len(selected),
                "lower_bound": len(packing),
                "disjoint_obligations": list(packing),
                "witnesses": [[list(old), list(new)] for old, new in selected],
            }
    raise ValueError("no matching disjoint lower bound for this instance")


def check(
    domain: set[Transition], targets: Targets, certificate: dict[str, Any]
) -> None:
    """Check both bounds against the entire domain, without running the search."""
    rows = certificate["witnesses"]
    packing = certificate["disjoint_obligations"]
    if not (
        isinstance(rows, list)
        and rows
        and all(isinstance(row, list) and len(row) == 2 for row in rows)
        and isinstance(packing, list)
        and type(certificate["minimum"]) is int
        and type(certificate["lower_bound"]) is int
        and certificate["minimum"]
        == len(rows)
        == len(packing)
        == certificate["lower_bound"]
    ):
        raise ValueError("inconsistent bounds")
    selected = {(state(a), state(b)) for a, b in rows}
    if len(selected) != len(rows) or not selected <= domain:
        raise ValueError("duplicate or infeasible witness")
    if any(selected.isdisjoint(hits) for hits in targets.values()):
        raise ValueError("uncovered obligation")
    if len(set(packing)) != len(packing) or not set(packing) <= targets.keys():
        raise ValueError("invalid lower-bound obligations")
    for pair in domain:
        if sum(pair in targets[k] for k in packing) > 1:
            raise ValueError(
                "one transition can satisfy multiple lower-bound obligations"
            )
