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

The inventory of selectors, classes and schedules is pinned by the Lean export
in ``formal/fixtures``, so a consistently shortened report is rejected. The
expected public findings, scope notes and header facts are stated here.
"""

import argparse
import csv
import hashlib
import json
import re
from itertools import combinations
from pathlib import Path

PROTOCOLS = ("fcntl", "setsockopt", "prctl")
ROUTES = ("stored", "live")
CHANGE_MODELS = ("shared", "per_selector")
OBJECTIVES = ("observations", "detection", "builds")
FIXTURES = Path(__file__).resolve().parents[3] / "formal/fixtures"
FIELDS = {
    "selectors",
    "atoms",
    "contract",
    "unknown",
    "header_facts",
    "client_sha256",
    "provider_sha256",
    "classes",
    "schedules",
    "matrix",
    "lone_handlers",
    "reduced_observations",
    "reduced_detection",
    "mismatches",
    "controls",
    "checker",
    "counts",
    "seconds",
}
MISMATCHES = {
    "predicted",
    "reconstructed",
    "missed_by_detection",
    "detection_run",
    "lone_handlers",
}
REDUCED_RUN = "separate pass: one representative per public projection, stored and live"
SCOPE = {
    "fcntl": "C variadic argument protocols",
    "setsockopt": "C void pointer payloads",
    "prctl": "C variadic argument protocols",
}
# Never part of a schedule, and joined by a tempting but wrong grouping.
ROGUES = {
    "fcntl": "F_SETFD",
    "setsockopt": "SO_KEEPALIVE",
    "prctl": "PR_SET_KEEPCAPS",
}
WRONG_MERGES = {
    "fcntl": ["F_SETOWN_EX", "F_SET_RW_HINT"],
    "setsockopt": ["SO_LINGER", "TCP_CONGESTION"],
    "prctl": ["PR_GET_PDEATHSIG", "PR_GET_TSC"],
}
# Documented, but without one usable contract.
UNKNOWN = {
    "fcntl": ("F_GET_FILE_RW_HINT", "F_SET_FILE_RW_HINT"),
    "setsockopt": (
        "IP_ADD_MEMBERSHIP",
        "IP_DROP_MEMBERSHIP",
        "IP_MULTICAST_IF",
        "SO_ATTACH_FILTER",
    ),
    "prctl": ("PR_SET_MM", "PR_SET_SECCOMP"),
}
# Linux x86-64 macro numbers and glibc payload layouts.
NUMBERS = {
    "fcntl": {
        "F_GETFD": 1,
        "F_GETFL": 3,
        "F_GETOWN": 9,
        "F_GETSIG": 11,
        "F_GETLEASE": 1025,
        "F_GETPIPE_SZ": 1032,
        "F_GET_SEALS": 1034,
        "F_DUPFD": 0,
        "F_DUPFD_CLOEXEC": 1030,
        "F_SETFD": 2,
        "F_SETFL": 4,
        "F_SETOWN": 8,
        "F_SETSIG": 10,
        "F_SETLEASE": 1024,
        "F_NOTIFY": 1026,
        "F_SETPIPE_SZ": 1031,
        "F_ADD_SEALS": 1033,
        "F_SETLK": 6,
        "F_SETLKW": 7,
        "F_GETLK": 5,
        "F_OFD_GETLK": 36,
        "F_OFD_SETLK": 37,
        "F_OFD_SETLKW": 38,
        "F_SETOWN_EX": 15,
        "F_GETOWN_EX": 16,
        "F_GET_RW_HINT": 1035,
        "F_SET_RW_HINT": 1036,
    },
    "setsockopt": {
        "SO_REUSEADDR": 2,
        "SO_KEEPALIVE": 9,
        "SO_BROADCAST": 6,
        "SO_RCVBUF": 8,
        "SO_SNDBUF": 7,
        "SO_PRIORITY": 12,
        "SO_OOBINLINE": 10,
        "SO_DONTROUTE": 5,
        "SO_REUSEPORT": 15,
        "SO_RCVLOWAT": 18,
        "SO_TIMESTAMP": 29,
        "SO_LINGER": 13,
        "SO_RCVTIMEO": 20,
        "SO_SNDTIMEO": 21,
        "TCP_NODELAY": 1,
        "TCP_KEEPIDLE": 4,
        "TCP_KEEPINTVL": 5,
        "TCP_KEEPCNT": 6,
        "TCP_SYNCNT": 7,
        "TCP_USER_TIMEOUT": 18,
        "TCP_LINGER2": 8,
        "TCP_DEFER_ACCEPT": 9,
        "TCP_CONGESTION": 13,
        "IP_TTL": 2,
        "IP_TOS": 1,
        "IP_MTU_DISCOVER": 10,
        "IP_RECVTTL": 12,
        "IP_PKTINFO": 8,
        "IP_RECVERR": 11,
        "IP_MULTICAST_TTL": 33,
        "IP_MULTICAST_LOOP": 34,
        "IP_FREEBIND": 15,
        "IP_RECVTOS": 13,
    },
    "prctl": {
        "PR_GET_DUMPABLE": 3,
        "PR_GET_KEEPCAPS": 7,
        "PR_GET_TIMERSLACK": 30,
        "PR_SET_PDEATHSIG": 1,
        "PR_SET_DUMPABLE": 4,
        "PR_SET_KEEPCAPS": 8,
        "PR_SET_TIMERSLACK": 29,
        "PR_SET_CHILD_SUBREAPER": 36,
        "PR_SET_NO_NEW_PRIVS": 38,
        "PR_GET_NO_NEW_PRIVS": 39,
        "PR_SET_NAME": 15,
        "PR_GET_NAME": 16,
        "PR_GET_PDEATHSIG": 2,
        "PR_GET_CHILD_SUBREAPER": 37,
        "PR_GET_TSC": 25,
    },
}
LAYOUTS = {
    "sizeof(struct flock)": 32,
    "offsetof(struct flock, l_type)": 0,
    "offsetof(struct flock, l_whence)": 2,
    "offsetof(struct flock, l_start)": 8,
    "offsetof(struct flock, l_len)": 16,
    "offsetof(struct flock, l_pid)": 24,
    "sizeof(struct f_owner_ex)": 8,
    "offsetof(struct f_owner_ex, type)": 0,
    "offsetof(struct f_owner_ex, pid)": 4,
    "sizeof(struct linger)": 8,
    "offsetof(struct linger, l_onoff)": 0,
    "offsetof(struct linger, l_linger)": 4,
    "sizeof(struct timeval)": 16,
    "offsetof(struct timeval, tv_sec)": 0,
    "offsetof(struct timeval, tv_usec)": 8,
    "sizeof(int)": 4,
    "sizeof(unsigned long)": 8,
    "sizeof(uint64_t)": 8,
    "sizeof(void *)": 8,
}


def public_truth(name):
    """Verdict, exit code, class and exact findings of each visible edit."""
    symbol = f"proto_{name}"
    return {
        "visible": (
            "BREAKING",
            4,
            "true_positive",
            [["func_added", f"{symbol}_v2"], ["func_removed", symbol]],
        ),
        "api_break": (
            "API_BREAK",
            2,
            "source_break",
            [["enum_member_renamed", "proto_error"]],
        ),
        "addition": (
            "COMPATIBLE",
            0,
            "compatible",
            [["func_added", "proto_version"], ["public_surface_grew", "<surface>"]],
        ),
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


def digest(value, what):
    require(
        type(value) is str and re.fullmatch("[0-9a-f]{64}", value),
        f"{what}: not a SHA-256 digest",
    )
    return value


def lean_rows(filename, header):
    with (FIXTURES / filename).open(newline="", encoding="utf-8") as stream:
        records = list(csv.reader(stream))
    require(records and records[0] == header, f"unexpected header in {filename}")
    return records[1:]


def check_inventory(name, data):
    """Compare names, classes and schedules with the proved Lean export."""
    classes = lean_rows(
        "protocol_classes.csv",
        [
            "protocol",
            "change_model",
            "selector",
            "class",
            "representative",
            "irreducible",
        ],
    )
    shared = [row for row in classes if row[:2] == [name, "shared"]]
    lone = [row for row in classes if row[:2] == [name, "per_selector"]]
    for rows in (shared, lone):
        require(
            rows and [row[2] for row in rows] == data["selectors"],
            "selectors differ from the Lean export",
        )
    claimed = {
        member: [str(c["id"]), c["representative"]]
        for c in data["classes"]
        for member in c["members"]
    }
    require(
        claimed == {row[2]: row[3:5] for row in shared},
        "classes differ from the Lean export",
    )
    irreducible = [r[2] for r in shared if r[5] == "true" and r[2] == r[4]]
    require(
        irreducible == data["schedules"]["shared"]["observations"]["schedule"],
        "observations differ from the irreducible Lean classes",
    )
    minima = lean_rows(
        "protocol_minima.csv",
        [
            "protocol",
            "change_model",
            "objective",
            "candidates",
            "minimum",
            "schedule",
        ],
    )
    proved = {(row[1], row[2]): row[3:] for row in minima if row[0] == name}
    require(
        set(proved) == {(m, o) for m in CHANGE_MODELS for o in OBJECTIVES},
        "incomplete Lean minima",
    )
    require(
        data["atoms"] == proved["shared", "builds"][2].split(),
        "atoms differ from the Lean export",
    )
    require(set(data["schedules"]) == set(CHANGE_MODELS), "unexpected change models")
    for (model, objective), (candidates, minimum, chosen) in proved.items():
        size = len(data["selectors"])
        if objective == "builds":
            size = 2 ** (len(data["atoms"]) if model == "shared" else size) - 1
        claim = data["schedules"][model][objective]
        require(
            candidates == str(size)
            and str(claim["minimum"]) == minimum
            and claim["schedule"] == chosen.split(),
            f"{model} {objective} differs from the Lean export",
        )


def check_recorded_facts(name, data):
    require(set(data) == FIELDS, "missing or unexpected summary fields")
    require(
        set(data["contract"]) == {"passing", "admissible", "observable"}
        and all(type(t) is str and t.strip() for t in data["contract"].values()),
        "incomplete contract statement",
    )
    require(
        tuple(u["name"] for u in data["unknown"]) == UNKNOWN[name]
        and all(
            type(u["reason"]) is str
            and u["reason"].strip()
            and u["claim"] == "outside every claim"
            for u in data["unknown"]
        ),
        "the unknown selectors are missing or claimed",
    )
    require(data["header_facts"] == {**NUMBERS[name], **LAYOUTS}, "header facts differ")
    require(data["seconds"], "no timings")
    digest(data["client_sha256"], "client")
    digest(data["matrix"]["lines_sha256"], "observed lines")
    require(
        set(data["mismatches"]) == MISMATCHES
        and all(values == [] for values in data["mismatches"].values()),
        f"recorded or missing mismatches: {data['mismatches']}",
    )


def check_certificates(data, selectors, atoms, rows):
    """Recheck the optimizer's own lower bounds on the measured matrix."""
    shared = data["schedules"]["shared"]
    require(
        shared["observations"]["certificate"] == shared["observations"]["schedule"]
        and shared["builds"]["certificate"] == atoms,
        "missing lower-bound certificate",
    )
    packing = names(shared["detection"]["certificate"], "detection certificate")
    require(
        len(packing) == shared["detection"]["minimum"] and set(packing) <= set(atoms),
        "detection certificate has the wrong size",
    )
    columns = [rows[1 << atoms.index(atom)] for atom in packing]
    require(
        all(columns) and all(not a & b for a, b in combinations(columns, 2)),
        "one selector covers two certificate atoms",
    )
    for claim in data["schedules"]["per_selector"].values():
        require(claim["certificate"] == selectors, "missing lone certificate")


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


def check_detection_run(data, selectors, atoms, rows):
    """The schedule that ran alone must flag exactly the breaking builds."""
    chosen = data["schedules"]["shared"]["detection"]["schedule"]
    reference = {
        "old": 0,
        "control": 0,
        **{f"atom-{i}": rows[1 << i] for i in range(len(atoms))},
        "all-atoms": rows[-1],
    }
    flagged = data["reduced_detection"]
    require(set(flagged) == set(reference), "incomplete detection run")
    for variant, row in reference.items():
        wanted = [name for name in chosen if row >> selectors.index(name) & 1]
        require(
            flagged[variant] == wanted and bool(wanted) == bool(row),
            f"detection run differs for {variant}",
        )


def check_controls(name, data, selectors, atoms, rows):
    controls = data["controls"]
    require(
        controls["compatible"]
        == {"variant": "control", "broken": [], "binary_differs": True},
        "the compatible control failed",
    )
    rogue = controls["rogue"]
    require(
        rogue["selector"] == ROGUES[name]
        and controls["wrong_merge"]["pair"] == WRONG_MERGES[name],
        "unexpected control selectors",
    )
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
    left, right = (selectors.index(n) for n in controls["wrong_merge"]["pair"])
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


def check_checker(name, data, atoms, rows):
    checker = data["checker"]
    native = {
        "control": False,
        **{f"atom-{i}": bool(rows[1 << i]) for i in range(len(atoms))},
        "all-atoms": bool(rows[-1]),
        "rogue": True,
    }
    hidden = list(native)
    native |= {"visible": True, "api_break": False, "addition": False}
    public = public_truth(name)
    providers = data["provider_sha256"]
    require(set(providers) == {"old", *native}, "missing or unexpected providers")
    for variant, value in providers.items():
        digest(value, f"provider {variant}")
    # Renaming an enum constant is a pure source edit. All others change code.
    require(providers["api_break"] == providers["old"], "the source edit changed code")
    require(
        len(set(providers.values())) == len(providers) - 1,
        "two providers are the same binary",
    )

    require(checker["reduced_run"] == REDUCED_RUN, "unknown kind of reduced run")
    # Hidden edits share one projection, represented by its first member.
    representatives = ["control", *public]
    for field, variants in (("rows", native), ("reduced_rows", representatives)):
        found = [(row["variant"], row["route"]) for row in checker[field]]
        require(
            sorted(found) == sorted((v, r) for v in variants for r in ROUTES),
            f"missing or repeated checker runs in {field}",
        )
    notes = set()
    for row in (*checker["rows"], *checker["reduced_rows"]):
        variant = row["variant"]
        where = f"checker run {variant}/{row['route']}"
        verdict, code, label, findings = public.get(
            variant, ("NO_CHANGE", 0, "insufficient_observation", [])
        )
        answer = row["verdict"], row["exit_code"], row["classification"]
        require(answer == (verdict, code, label), f"{where}: {answer}")
        require(row["changes"] == findings, f"{where}: findings {row['changes']}")
        require(row["expected"] == [verdict, code, findings], f"{where}: expectation")
        require(row["native_break"] is native[variant], f"{where}: native effect")
        require(row["error"] == "", f"{where}: {row['error']}")
        # Only the withdrawn entry has no shared unverified protocol.
        prefix = f"{SCOPE[name]} unverified for 1 shared export(s) ('proto_{name}'). "
        require(
            len(row["scope"]) == (variant != "visible")
            and all(note.startswith(prefix) for note in row["scope"]),
            f"{where}: scope note",
        )
        notes.update(row["scope"])
    require(len(notes) == 1, "scope notes differ between runs")
    require(
        checker["projections"] == [hidden, *([variant] for variant in public)],
        "hidden edits do not share one public projection",
    )
    for field in (
        "projection_disagreements",
        "false_positives",
        "false_negatives",
        "errors",
    ):
        require(checker[field] == [], f"checker {field}: {checker[field]}")


def check_protocol(name, data):
    check_recorded_facts(name, data)
    selectors = names(data["selectors"], "selectors")
    atoms = names(data["atoms"], "atoms")
    # Bound the work on malformed external reports.
    require(len(atoms) <= 12 and len(selectors) <= 40, "matrix too large")
    rows = integers(data["matrix"]["rows"], 1 << len(selectors), "matrix")
    require(len(rows) == 1 << len(atoms), "the matrix is not complete")
    computed = hashlib.sha256(json.dumps(rows, separators=(",", ":")).encode())
    require(computed.hexdigest() == data["matrix"]["sha256"], "matrix digest differs")
    require(rows[0] == 0, "the empty change broke a call")
    for change, row in enumerate(rows):
        union = 0
        for i in bits(change):
            union |= rows[1 << i]
        require(row == union, f"change {change} is not the union of its atoms")
    require(data["matrix"]["projections"] == 1, "a hidden edit is public")
    needed = check_classes(data["classes"], selectors, atoms, rows)
    lone = integers(data["lone_handlers"], 1 << len(selectors), "lone handlers")
    examined = check_schedules(data, selectors, atoms, rows, lone)
    check_certificates(data, selectors, atoms, rows)
    check_inventory(name, data)
    check_reduced(data, needed, selectors, atoms, rows)
    check_detection_run(data, selectors, atoms, rows)
    check_controls(name, data, selectors, atoms, rows)
    check_checker(name, data, atoms, rows)

    shared = data["schedules"]["shared"]
    chosen = {o: shared[o]["minimum"] for o in OBJECTIVES}
    counts = {
        "full": {
            "library_builds": len(rows),
            "client_calls": len(rows) * len(selectors),
            "checker_runs": len(data["checker"]["rows"]),
        },
        "reduced": {
            "observation_builds": 1 + len(atoms),
            "observation_calls": (1 + len(atoms)) * chosen["observations"],
            "detection_builds": len(data["reduced_detection"]),
            "detection_calls": len(data["reduced_detection"]) * chosen["detection"],
            "checker_runs": len(data["checker"]["reduced_rows"]),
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
    require(set(data) == {"backend", "protocols"}, "unexpected summary fields")
    require(tuple(data["protocols"]) == PROTOCOLS, "missing or unexpected protocol")
    result = {}
    for name, protocol in data["protocols"].items():
        try:
            result[name] = check_protocol(name, protocol)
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
