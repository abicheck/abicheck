# SPDX-License-Identifier: Apache-2.0
"""Separate witness counts, candidate classes and levels of proof."""

from collections import Counter
from itertools import combinations
from typing import Any

# The historical P0 registry stays frozen. These rules are audited in
# addition to P0, including protocols whose behavior needs usage evidence.
ADDITIONAL_RULES = {
    "I1": "load-image",
    "B1": "bind-symbol",
    "B2": "access-storage",
    "B3": "access-storage",
    "K1": "use-compiled-value",
    "K2": "run-protocol",
    **{f"P{i}": "transfer-call" for i in range(1, 7)},
}


def catalog_counts(
    classes: list[dict[str, str]],
    witnesses: list[dict[str, str]],
    rules: set[str] | None = None,
) -> dict[str, int]:
    """Permit many-to-many links without counting scenarios as distinct classes."""
    identifiers: set[str] = set()
    references: set[str] = set()
    scopes: Counter[str] = Counter()
    for row in classes:
        key, scope = row["id"], row["scope"]
        links = row["witnesses"].split()
        if not all(row.values()) or not links or key in identifiers:
            raise ValueError(f"missing or duplicate candidate class: {key}")
        if scope not in {"abi", "behavior", "context", "protocol", "api"}:
            raise ValueError(f"{key}: unknown classification {scope}")
        if len(set(links)) != len(links):
            raise ValueError(f"{key}: repeated witness")
        references.update(links)
        identifiers.add(key)
        scopes[scope] += 1
    if rules is not None:
        sources = {
            token
            for row in classes
            for token in row["source"].split()
            if len(token) == 2 and token[0].isupper() and token[1].isdigit()
        }
        if sources != rules:
            raise ValueError(f"unmatched rules: {sorted(sources ^ rules)}")
    unmatched = {row["class"] for row in witnesses} ^ references
    if unmatched:
        raise ValueError(f"unmatched witnesses: {sorted(unmatched)}")
    return dict(sorted(scopes.items()))


def proof_counts(ledger: list[dict[str, str]]) -> dict[str, Any]:
    """A nested experiment never increases the number of proved parent rules."""
    result: dict[str, Any] = {}
    for kind in ("family", "interaction", "fragment"):
        group = [r for r in ledger if r["kind"] == kind]
        result[kind] = {
            "rows": len(group),
            "model_proved": sum(r["model"] == "proved" for r in group),
            "generator_proved": sum(r["generator"] == "proved" for r in group),
            "checker_tested": sum(r["checker"] == "tested" for r in group),
        }
    if sum(g["rows"] for g in result.values()) != len(ledger):
        raise ValueError("unknown obligation kind")
    return result


def pair_screen(ledger: list[dict[str, str]]) -> list[dict[str, str]]:
    """Enumerate unordered distinct families, without assuming joint feasibility."""
    families = [r["rule"] for r in ledger if r["kind"] == "family"]
    pairs = {frozenset(pair): [] for pair in combinations(families, 2)}
    for row in ledger:
        if row["kind"] != "interaction":
            continue
        parts = row["rule"].split("×")
        if (
            len(parts) < 2
            or len(parts) != len(set(parts))
            or not set(parts) <= set(families)
        ):
            raise ValueError(f"invalid interaction: {parts}")
        if len(parts) == 2:
            pairs[frozenset(parts)].append(row["rule"])
    return [
        {
            "left": left,
            "right": right,
            "ledger_rows": " ".join(pairs[frozenset((left, right))]),
            "status": "nominated"
            if pairs[frozenset((left, right))]
            else "unclassified",
        }
        for left, right in combinations(families, 2)
    ]
