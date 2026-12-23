# SPDX-License-Identifier: Apache-2.0
"""Independently exhaust smaller schedules of the measured protocol matrix.

Run with Python 3.11+ and the standard library alone. The input is the raw
matrix in ``summary.json``: bit ``s`` of row ``c`` says that the old call with
selector ``s`` broke under the set of atoms ``c``. Neither the model that
predicted the matrix nor its lower-bound certificates are used.

Subsets are enumerated over raw selectors, not over classes, so no argument
about equal columns is needed. Two larger spaces use a short argument:

* lone handlers: adding a selector to a sufficient schedule keeps it
  sufficient, so when every subset without one selector fails, every smaller
  subset fails;
* builds: the dependency sets "all atoms" and "all atoms but ``a``" give
  different answers only on a change inside ``{a}``. Every nonempty change is
  examined for every ``a``. Up to five atoms all smaller build lists are
  enumerated as well.
"""

import argparse
import hashlib
import json
from itertools import combinations
from pathlib import Path

PROTOCOLS = ("fcntl", "setsockopt", "prctl")
ROUTES = ("stored", "live")
OBJECTIVES = ("observations", "detection", "builds")
PUBLIC = {
    "visible": ("BREAKING", 4, "true_positive"),
    "api_break": ("API_BREAK", 2, "source_break"),
    "addition": ("COMPATIBLE", 0, "compatible"),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def bits(mask):
    return [i for i in range(mask.bit_length()) if mask >> i & 1]


def integers(values, limit, what):
    require(
        isinstance(values, list)
        and all(type(v) is int and 0 <= v < limit for v in values),
        f"invalid {what}",
    )
    return values


def names(values, what):
    require(
        isinstance(values, list)
        and values
        and all(type(v) is str for v in values)
        and len(set(values)) == len(values),
        f"invalid {what}",
    )
    return values


def observes(worlds, probes):
    """Equal scheduled outcomes imply equal outcomes of every selector."""
    return len({row & probes for row in worlds}) == len(worlds)


def detects(worlds, probes):
    """Every change that breaks some selector breaks a scheduled one."""
    return all(row & probes for row in worlds if row)


def exhaust(worlds, count, sufficient, size, what):
    """Reject every schedule of fewer than ``size`` raw selectors."""
    examined = 0
    for smaller in range(size):
        for subset in combinations([1 << i for i in range(count)], smaller):
            examined += 1
            if sufficient(worlds, sum(subset)):
                raise ValueError(f"{what}: smaller schedule {bits(sum(subset))}")
    return examined


def identifies(changes, atoms):
    """Whether the break answers of ``changes`` separate all dependency sets."""
    answers = {
        tuple(bool(needed & change) for change in changes)
        for needed in range(1 << atoms)
    }
    return len(answers) == 1 << atoms


def build_minimum(atoms):
    """The fewest changes that identify any dependency set."""
    everything = (1 << atoms) - 1
    for atom in range(atoms):
        without = everything & ~(1 << atom)
        useful = [
            change
            for change in range(1, 1 << atoms)
            if bool(change & everything) != bool(change & without)
        ]
        require(useful == [1 << atom], "a build other than a single atom suffices")
    require(identifies([1 << i for i in range(atoms)], atoms), "builds insufficient")
    if atoms <= 5:
        for size in range(atoms):
            for changes in combinations(range(1, 1 << atoms), size):
                require(not identifies(changes, atoms), f"fewer builds: {changes}")
    return atoms


def check_claim(claim, minimum, what):
    chosen = names(claim["schedule"], f"{what} schedule")
    require(type(claim["minimum"]) is int, f"{what}: minimum is not a number")
    require(claim["certified"] is True, f"{what}: not certified by the optimizer")
    require(
        len(chosen) == claim["minimum"] == minimum,
        f"{what}: claimed {claim['minimum']} with {len(chosen)} entries, "
        f"exhaustive minimum {minimum}",
    )


def check_schedules(data, selectors, atoms, rows, lone):
    index = {name: i for i, name in enumerate(selectors)}
    shared, per_selector = (
        data["schedules"]["shared"],
        data["schedules"]["per_selector"],
    )
    for claims in (shared, per_selector):
        require(set(claims) == set(OBJECTIVES), "unexpected objectives")
    worlds = set(rows)
    examined = {}
    for objective, sufficient in (("observations", observes), ("detection", detects)):
        claim = shared[objective]
        chosen = names(claim["schedule"], objective)
        require(set(chosen) <= set(index), f"{objective}: unknown selector")
        require(
            sufficient(worlds, sum(1 << index[name] for name in chosen)),
            f"{objective}: insufficient schedule {chosen}",
        )
        examined[objective] = exhaust(
            worlds, len(selectors), sufficient, len(chosen), objective
        )
        check_claim(claim, len(chosen), objective)
    require(shared["builds"]["schedule"] == atoms, "builds: not the single atoms")
    check_claim(shared["builds"], build_minimum(len(atoms)), "builds")

    # One measured world per lone handler, and the unchanged world.
    count = len(selectors)
    require(lone == [1 << i for i in range(count)], "a lone handler broke others")
    lone_worlds = {0, *lone}
    everything = (1 << count) - 1
    for name, sufficient in (("observations", observes), ("detection", detects)):
        require(sufficient(lone_worlds, everything), f"lone {name}: insufficient")
        for i in range(count):
            require(
                not sufficient(lone_worlds, everything & ~(1 << i)),
                f"lone {name}: {selectors[i]} is not needed",
            )
    for name in OBJECTIVES:
        require(per_selector[name]["schedule"] == selectors, f"lone {name}: schedule")
        check_claim(per_selector[name], count, f"lone {name}")
    return examined


def check_classes(claimed, selectors, atoms, rows):
    """Recompute the partition by equal outcome columns."""
    groups = {}
    for i, name in enumerate(selectors):
        column = tuple(row >> i & 1 for row in rows)
        groups.setdefault(column, []).append(name)
    expected = [
        {
            "id": number,
            "members": members,
            "atoms": [a for i, a in enumerate(atoms) if column[1 << i]],
            "representative": members[0],
        }
        for number, (column, members) in enumerate(groups.items())
    ]
    require(claimed == expected, "classes differ from equal outcome columns")
    return {name: set(c["atoms"]) for c in expected for name in c["members"]}


def check_reduced(data, needed, selectors, atoms, rows):
    """Repeat the reconstruction from the separately recorded reduced run."""
    hits = data["reduced_observations"]
    chosen = data["schedules"]["shared"]["observations"]["schedule"]
    require(set(hits) == set(chosen), "reduced run did not follow the schedule")
    for name, seen in hits.items():
        require(set(seen) == needed[name], f"reduced run differs for {name}")
    rebuilt = {
        name: set().union(*(hits[s] for s in chosen if needed[s] <= needed[name]))
        for name in selectors
    }
    for change, row in enumerate(rows):
        changed = {atoms[i] for i in bits(change)}
        wanted = sum(1 << i for i, n in enumerate(selectors) if rebuilt[n] & changed)
        require(row == wanted, f"reconstruction differs for {sorted(changed)}")


def check_controls(data, selectors, atoms, rows):
    controls = data["controls"]
    require(
        controls["compatible"]
        == {"variant": "control", "broken": [], "binary_differs": True},
        "the compatible control failed",
    )
    rogue = controls["rogue"]
    require(
        rogue["broken_in_full_run"] == [rogue["selector"]]
        and rogue["selector"] in selectors
        and rogue["outcome"] == "model_boundary_violation"
        and rogue["broken_in_schedules"] == {"observations": [], "detection": []},
        "the rogue handler is not a model boundary violation",
    )
    shared = data["schedules"]["shared"]
    for objective in ("observations", "detection"):
        require(
            rogue["selector"] not in shared[objective]["schedule"],
            "the rogue selector is scheduled",
        )
    left, right = (selectors.index(name) for name in controls["wrong_merge"]["pair"])
    separating = [
        atom
        for i, atom in enumerate(atoms)
        if (rows[1 << i] >> left & 1) != (rows[1 << i] >> right & 1)
    ]
    require(
        separating and controls["wrong_merge"]["separating_atoms"] == separating,
        "no measured change separates the wrongly merged pair",
    )
    require(
        controls["source_break"] == {"old": True, "api_break": False},
        "the public constant edit is not a source break",
    )


def check_checker(data, atoms, rows):
    checker = data["checker"]
    native = {
        "control": False,
        **{f"atom-{i}": bool(rows[1 << i]) for i in range(len(atoms))},
        "all-atoms": bool(rows[-1]),
        "rogue": True,
    }
    hidden = list(native)
    native |= {"visible": True, "api_break": False, "addition": False}
    seen = {(row["variant"], row["route"]) for row in checker["rows"]}
    require(
        len(seen) == len(checker["rows"])
        and seen == {(v, r) for v in native for r in ROUTES},
        "missing or repeated checker runs",
    )
    for row in checker["rows"]:
        name = row["variant"]
        answer = row["verdict"], row["exit_code"], row["classification"]
        wanted = PUBLIC.get(name, ("NO_CHANGE", 0, "insufficient_observation"))
        require(
            answer == wanted and row["native_break"] is native[name],
            f"checker run {name}/{row['route']}: {answer}",
        )
        require(not row["error"], f"checker run {name}: {row['error']}")
        require(bool(row["changes"]) is (name in PUBLIC), f"{name}: findings")
        # Only the withdrawn entry has no shared unverified protocol.
        require(len(row["scope"]) == (name != "visible"), f"{name}: scope note")
    require(
        checker["projections"] == [hidden, *([name] for name in PUBLIC)],
        "hidden edits do not share one public projection",
    )
    for field in (
        "projection_disagreements",
        "false_positives",
        "false_negatives",
        "errors",
    ):
        require(checker[field] == [], f"checker {field}: {checker[field]}")


def check_protocol(data):
    selectors = names(data["selectors"], "selectors")
    atoms = names(data["atoms"], "atoms")
    # Bound the work on malformed external reports.
    require(len(atoms) <= 12 and len(selectors) <= 40, "matrix too large")
    rows = integers(data["matrix"]["rows"], 1 << len(selectors), "matrix")
    require(len(rows) == 1 << len(atoms), "the matrix is not complete")
    digest = hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode())
    require(digest.hexdigest() == data["matrix"]["sha256"], "matrix digest differs")
    require(rows[0] == 0, "the empty change broke a call")
    for change, row in enumerate(rows):
        union = 0
        for i in bits(change):
            union |= rows[1 << i]
        require(row == union, f"change {change} is not the union of its atoms")
    require(data["matrix"]["projections"] == 1, "a hidden edit is public")
    for unknown in data["unknown"]:
        require(
            unknown["name"] not in selectors
            and unknown["claim"] == "outside every claim",
            f"claim about the unknown selector {unknown['name']}",
        )
    for name, values in data["mismatches"].items():
        require(values == [], f"recorded mismatches: {name}")

    needed = check_classes(data["classes"], selectors, atoms, rows)
    lone = integers(data["lone_handlers"], 1 << len(selectors), "lone handlers")
    examined = check_schedules(data, selectors, atoms, rows, lone)
    check_reduced(data, needed, selectors, atoms, rows)
    check_controls(data, selectors, atoms, rows)
    check_checker(data, atoms, rows)

    shared = data["schedules"]["shared"]
    chosen = {name: shared[name]["minimum"] for name in OBJECTIVES}
    counts = {
        "full": {
            "library_builds": len(rows),
            "client_calls": len(rows) * len(selectors),
            "checker_runs": len(data["checker"]["rows"]),
        },
        "reduced": {
            "library_builds": 1 + len(atoms),
            "client_calls": (1 + len(atoms)) * chosen["observations"],
            "checker_runs": len(data["checker"]["projections"]) * len(ROUTES),
        },
        "per_release_calls": {
            "full": len(selectors),
            "observations": chosen["observations"],
            "detection": chosen["detection"],
        },
    }
    require(data["counts"] == counts, "reported counts differ from the evidence")
    return {
        "selectors": len(selectors),
        "classes": len(data["classes"]),
        "minima": chosen,
        "smaller_schedules_rejected": examined,
    }


def verify(data, backend):
    require(data["backend"] == backend, "wrong backend")
    require(tuple(data["protocols"]) == PROTOCOLS, "missing or unexpected protocol")
    result = {}
    for name, protocol in data["protocols"].items():
        try:
            result[name] = check_protocol(protocol)
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            raise ValueError(f"{name}: {type(exc).__name__}: {exc}") from exc
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), required=True)
    args = parser.parse_args()
    try:
        result = verify(
            json.loads(args.summary.read_text(encoding="utf-8")), args.backend
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        parser.error(f"{args.summary}: {exc}")
    for name, minima in result.items():
        print(name, args.backend, json.dumps(minima))


if __name__ == "__main__":
    main()
