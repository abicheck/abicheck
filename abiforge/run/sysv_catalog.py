# SPDX-License-Identifier: Apache-2.0
"""Separate witness counts, candidate classes and levels of proof."""

import json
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


def return_combinations() -> list[dict[str, str]]:
    """Partition mask pairs by the families of newly lost components."""
    groups = {
        "P1": 0b01111100001,  # RBX and RBP, R12 through R15
        "P2": 2,
        "P3": 16,
        "P4": 4,
        "P5": 8,
        "P6": 1024,
    }
    rows = []
    for n in range(7):
        for selected in combinations(groups, n):
            keys = [
                k
                for k in range(2048)
                if tuple(name for name, bits in groups.items() if bits & k) == selected
            ]
            # A newly lost bit forces (0,1). Other bits admit three pairs.
            pairs = sum(3 ** (11 - k.bit_count()) for k in keys)
            # Partial and clean outcomes coincide at the two endpoints.
            reports = sum(1 if k in (0, 2047) else 2 for k in keys)
            support = sum(groups[name] for name in selected)
            spare = (support + 1) & ~support & 2047
            rows.append(
                {
                    "support": str(support),
                    "outside_bit": str(spare),
                    "new_losses": "×".join(selected) or "none",
                    "mask_pairs": str(pairs),
                    "reports": str(reports),
                    "example_mask": str(keys[0]),
                    "lean": "JointReturn.table_covers + minimum_reports + evidence_injective + replace_slice + distinguishing_context",
                    "native": "tests/test_sysv_boundary_witnesses.py::test_saved_register_matrix",
                    "diagnostic": "sysv_return_state_violated" if selected else "none",
                    "old": "L0",
                    "new": "L0",
                    "scope": "normal return, eleven preservation bits",
                    "remaining": "machine-code refinement",
                }
            )
    return rows


def side_profiles(
    witnesses: list[dict[str, str]], levels: dict[str, int]
) -> list[dict[str, str]]:
    """Keep alternatives paired. A context level alone does not identify either side."""
    result = []
    for row in witnesses:
        common = {
            "witness": row["class"],
            "scope": row["checker_coverage"],
            "external_fact": row["external_fact"],
        }
        if not row["minimal_profiles"]:
            if row["checker_coverage"] != "conditional":
                raise ValueError(f"missing evidence for {row['class']}")
            result.append(
                {
                    **common,
                    "subcase": "",
                    "route": "unmeasured",
                    "old": "unknown",
                    "new": "unknown",
                    "old_level": "unknown",
                    "new_level": "unknown",
                }
            )
            continue
        raw = json.loads(row["minimal_profiles"])
        for route, entries in (
            raw.items() if isinstance(raw, dict) else [("native", raw)]
        ):
            groups = entries if isinstance(entries, dict) else {"": entries}
            for subcase, profiles in groups.items():
                for profile in profiles:
                    sides = {"old": {"elf"}, "new": {"elf"}}
                    for axis in profile:
                        which, sep, fact = axis.partition(".")
                        if sep:
                            sides[which].add(fact)
                        else:
                            for facts in sides.values():
                                facts.add(axis)
                    result.append(
                        {
                            **common,
                            "subcase": subcase,
                            "route": route,
                            **{k: "+".join(sorted(v)) for k, v in sides.items()},
                            **{
                                f"{k}_level": f"L{max(levels[a] for a in v)}"
                                for k, v in sides.items()
                            },
                        }
                    )
    return result
