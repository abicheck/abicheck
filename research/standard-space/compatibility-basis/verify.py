# SPDX-License-Identifier: Apache-2.0
"""Independently exhaust smaller subsets of the recorded D1 transitions.

Run with Python 3.11+ and the standard library alone. The six measured hit
sets are inputs. Neither the optimizer nor its lower-bound proof is used.
"""

import argparse
import json
from itertools import combinations, product
from pathlib import Path

FAULTS = (
    "missing-offset",
    "drop-member",
    "swap-direction",
    "omit-size",
    "multi-edit-mask",
    "policy-downgrade",
)
STATES = tuple(product((False, True), (False, True), (2, 3, 4)))
# The two unsigned transitions in formal/fixtures/array_address_basis.csv.
PINS = (
    ((False, False, 2), (False, True, 2)),
    ((False, False, 2), (False, False, 3)),
)


def state(values):
    signed, moved, stride = values
    if type(signed) is not bool or type(moved) is not bool or type(stride) is not int:
        raise ValueError("invalid Row state")
    return signed, moved, stride


def objectives(detector):
    trials = detector["trials"]
    pairs = [(state(t["old"]), state(t["new"])) for t in trials]
    if len(pairs) != len(STATES) ** 2 or set(pairs) != set(product(STATES, repeat=2)):
        raise ValueError("expected all 144 distinct directed transitions")
    pins = {pairs.index(pair) for pair in PINS}
    for i, trial in enumerate(trials):
        if trial["status"] != "passed" or trial["selected"] is not (i in pins):
            raise ValueError(f"failed trial or wrong Lean selection at row {i}")

    matrix = detector["fault_matrix"]
    if set(matrix) != set(FAULTS):
        raise ValueError("expected the six D1 faults")
    faults = []
    for name in FAULTS:
        hits = matrix[name]["detected_by"]
        if (
            not isinstance(hits, list)
            or not hits
            or any(type(i) is not int or not 0 <= i < len(pairs) for i in hits)
            or len(hits) != len(set(hits))
        ):
            raise ValueError(f"invalid detection rows for {name}")
        faults.append(set(hits))

    # An isolated change in one address parameter can expose the omission
    # of that parameter. Signedness is projected away for this objective.
    offset, stride = set(), set()
    for i, ((_, a, b), (_, c, d)) in enumerate(pairs):
        if a != c and b == d:
            offset.add(i)
        if a == c and b != d:
            stride.add(i)
    address = faults + [offset, stride]
    return pairs, {
        "faults": faults,
        "faults_and_address": address,
        "pinned": address + [{i} for i in pins],
    }


def minimum(pairs, targets, claim):
    def covers(rows):
        return all(not hits.isdisjoint(rows) for hits in targets)

    rows = [pairs.index((state(a), state(b))) for a, b in claim["witnesses"]]
    size = len(rows)
    # Bound the work to this pilot even on malformed external reports.
    if not 1 <= size <= 3 or len(set(rows)) != size or not covers(rows):
        raise ValueError("invalid or insufficient witness set")
    for k in range(size):
        for subset in combinations(range(len(pairs)), k):
            if covers(subset):
                raise ValueError(f"smaller cover found at rows {subset}")
    for field in ("minimum", "lower_bound"):
        if type(claim[field]) is not int or claim[field] != size:
            raise ValueError(f"{field} disagrees with exhaustive minimum {size}")
    return size


def verify(data, standard, backend):
    profile = data["profile"]
    detector = data["detector"]
    cert = data["selection_certificate"]
    if (
        profile["standard"] != standard
        or profile["backend"] != backend
        or profile != cert["profile"]
        or any(
            profile[k] != detector[k]
            for k in ("compiler", "target", "standard", "backend")
        )
        or any(
            item["operation"] != "array-member-address"
            for item in (data, detector, cert)
        )
        or cert["unit"] != "directed-transition"
        or cert["candidates"] != 144
    ):
        raise ValueError("wrong profile or certificate scope")
    for key in ("baseline_and_controls", "seeded_faults", "selection_certificate"):
        if data["checks"][key] is not True:
            raise ValueError(f"failed audit check {key}")
    pairs, targets = objectives(detector)
    claims = cert["objectives"]
    if set(claims) != set(targets):
        raise ValueError("missing or unexpected selection objective")
    minima = {}
    for name, hits in targets.items():
        try:
            minima[name] = minimum(pairs, hits, claims[name])
        except ValueError as exc:
            raise ValueError(f"{name}: {exc}") from exc
    return minima


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    parser.add_argument("c17", type=Path, help="C17 audit.json")
    parser.add_argument("cpp17", type=Path, help="C++17 audit.json")
    args = parser.parse_args()
    for standard, path in (("c17", args.c17), ("c++17", args.cpp17)):
        try:
            minima = verify(
                json.loads(path.read_text(encoding="utf-8")), standard, args.backend
            )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            parser.error(f"{path}: {exc}")
        print(standard, args.backend, json.dumps(minima))


if __name__ == "__main__":
    main()
