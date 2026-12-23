# SPDX-License-Identifier: Apache-2.0
"""Compare reduced and full schedules of real C protocols on frozen clients.

For each protocol every set of modelled atoms is built and every selector is
run on it by one frozen client. This measured matrix is the reference for the
classes and schedules derived from the documented contracts. The reduced run
then uses separate builds and only the minimum schedules, and its
reconstruction must equal the reference in every cell.

The public checker runs on selected replacements, and then once more on one
replacement per public projection. A hidden break it does not report is
recorded as insufficient observation, never as compatibility.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, TypeVar

from abiforge.model.c_protocol_classes import (
    CHANGE_MODELS,
    OBJECTIVES,
    dependencies,
    partition,
    predicted,
    schedule,
)
from abiforge.model.c_protocols import PROTOCOLS, Protocol
from abiforge.run.c_abi_l2 import _check_report
from abiforge.run.c_hidden_contracts import _SCOPE, _config, _dump
from abiforge.run.c_protocol_clients import (
    EXPECTED,
    SYMBOLS,
    Client,
    baseline,
    broken,
    build,
    provider,
    verify_headers,
)

_WORKERS = 4
_A = TypeVar("_A")
_B = TypeVar("_B")

# One selector that no minimum schedule contains. Its handler is changed
# alone, which contradicts the documented shared decoder.
ROGUES = {
    "fcntl": "F_SETFD",
    "setsockopt": "SO_KEEPALIVE",
    "prctl": "PR_SET_KEEPCAPS",
}
# Pairs that a grouping by register and size, by optname, or by C type joins.
WRONG_MERGES = {
    "fcntl": ("F_SETOWN_EX", "F_SET_RW_HINT"),
    "setsockopt": ("SO_LINGER", "TCP_CONGESTION"),
    "prctl": ("PR_GET_PDEATHSIG", "PR_GET_TSC"),
}
_ROUTES = ("stored", "live")


def _parallel(work: Callable[[_A], _B], items: Iterable[_A]) -> list[_B]:
    with ThreadPoolExecutor(_WORKERS) as pool:
        return list(pool.map(work, items))


def _sha256(value: object) -> str:
    text = json.dumps(value, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()


def _changed(atoms: tuple[str, ...], mask: int) -> frozenset[str]:
    return frozenset(name for i, name in enumerate(atoms) if mask >> i & 1)


def _mask(names: Iterable[str], members: Iterable[str]) -> int:
    wanted = set(members)
    return sum(1 << i for i, name in enumerate(names) if name in wanted)


def full_matrix(protocol: Protocol, client: Client, root: Path) -> dict[str, Any]:
    """Build every atom set and run every selector on each of them."""
    selectors = tuple(s.name for s in protocol.selectors)
    with tempfile.TemporaryDirectory(dir=root, prefix="matrix-") as scratch:

        def measure(mask: int) -> tuple[int, str, str, list[str]]:
            folder = Path(scratch) / str(mask)
            made = build(
                folder, provider(protocol.name, _changed(protocol.atoms, mask))
            )
            lines = client.observe(folder, selectors)
            shutil.rmtree(folder)
            return (
                _mask(selectors, broken(protocol.name, lines)),
                made["elf_sha256"],
                _sha256(made["public"]),
                list(lines.values()),
            )

        cells = _parallel(measure, range(1 << len(protocol.atoms)))
    rows = [cell[0] for cell in cells]
    if rows[0]:
        raise ValueError(f"{protocol.name}: the empty change is not compatible")
    if len({cell[1] for cell in cells}) != len(cells):
        raise ValueError(f"{protocol.name}: two atom sets gave the same binary")
    return {
        "rows": rows,
        "sha256": _sha256(rows),
        "lines_sha256": _sha256([cell[3] for cell in cells]),
        "projections": len({cell[2] for cell in cells}),
    }


def lone_handlers(protocol: Protocol, client: Client, root: Path) -> list[int]:
    """Change each selector's handler alone and run every selector on it."""
    selectors = tuple(s.name for s in protocol.selectors)
    with tempfile.TemporaryDirectory(dir=root, prefix="lone-") as scratch:

        def measure(name: str) -> int:
            folder = Path(scratch) / name
            build(folder, provider(protocol.name, solo=name))
            lines = client.observe(folder, selectors)
            shutil.rmtree(folder)
            return _mask(selectors, broken(protocol.name, lines))

        return _parallel(measure, selectors)


def reconstruct(
    protocol: Protocol, scheduled: tuple[str, ...], hits: dict[str, set[str]]
) -> list[int]:
    """Fill the whole matrix from scheduled selectors on single-atom builds.

    ``hits`` maps a scheduled selector to the atoms whose lone change broke
    it. The contract only says which scheduled selectors depend on nothing
    outside the dependencies of the selector being filled in.
    """
    needed = dependencies(protocol)
    if set(hits) != set(scheduled):
        raise ValueError(f"{protocol.name}: observations are not the schedule")
    columns = [
        _mask(
            protocol.atoms,
            set().union(*(hits[s] for s in scheduled if needed[s] <= needed[name])),
        )
        for name in needed
    ]
    return [
        sum(1 << i for i, column in enumerate(columns) if column & change)
        for change in range(1 << len(protocol.atoms))
    ]


def differences(
    protocol: Protocol, left: list[int], right: list[int]
) -> list[dict[str, Any]]:
    """Every cell that differs, named, or a length error."""
    if len(left) != len(right):
        raise ValueError(f"{protocol.name}: {len(left)} rows and {len(right)} rows")
    return [
        {
            "change": sorted(_changed(protocol.atoms, mask)),
            "selector": selector.name,
            "left": bool(a >> i & 1),
            "right": bool(b >> i & 1),
        }
        for mask, (a, b) in enumerate(zip(left, right, strict=True))
        for i, selector in enumerate(protocol.selectors)
        if (a ^ b) >> i & 1
    ]


def missed_changes(protocol: Protocol, rows: list[int], probes: int) -> list[Any]:
    """Changes where the probes and the full client disagree on any break."""
    return [
        sorted(_changed(protocol.atoms, mask))
        for mask, row in enumerate(rows)
        if bool(row) != bool(row & probes)
    ]


def _variants(protocol: Protocol) -> dict[str, dict[str, Any]]:
    """Kept replacements: arguments of ``provider`` and the native group."""
    return {
        "old": {},
        "control": {"edit": "control"},
        **{f"atom-{i}": {"change": [a]} for i, a in enumerate(protocol.atoms)},
        "all-atoms": {"change": protocol.atoms},
        "rogue": {"solo": ROGUES[protocol.name]},
        "visible": {"edit": "visible"},
        "api_break": {"edit": "api_break"},
        "addition": {"edit": "addition"},
    }


def _source_break(root: Path) -> dict[str, bool]:
    """Rebuild a source client that names the constant renamed by api_break."""
    source = root / "constant.c"
    source.write_text(
        '#include "api.h"\nint code(void) { return PROTO_UNSUPPORTED; }\n'
    )
    result = {}
    for name in ("old", "api_break"):
        process = subprocess.run(
            ["gcc", "-std=c17", "-fsyntax-only", "-I", root / name, source],
            text=True,
            capture_output=True,
            timeout=60,
        )
        if process.returncode and "PROTO_UNSUPPORTED" not in process.stderr:
            raise ValueError(f"unexpected source failure: {process.stderr}")
        result[name] = process.returncode == 0
    if result != {"old": True, "api_break": False}:
        raise ValueError(f"the header edit is not a source break: {result}")
    return result


# Verdict, exit code, and exact findings for each kind of public projection.
def _public_truth(symbol: str, variant: str) -> tuple[str, int, set[tuple[str, str]]]:
    return {
        "visible": (
            "BREAKING",
            4,
            {("func_removed", symbol), ("func_added", f"{symbol}_v2")},
        ),
        # Source that names the old constant no longer compiles. An enum
        # constant has no symbol, so old binaries are unaffected.
        "api_break": ("API_BREAK", 2, {("enum_member_renamed", "proto_error")}),
        "addition": (
            "COMPATIBLE",
            0,
            {("func_added", "proto_version"), ("public_surface_grew", "<surface>")},
        ),
    }.get(variant, ("NO_CHANGE", 0, set()))


def _check(
    protocol: Protocol,
    root: Path,
    variant: str,
    route: str,
    backend: str,
    builds: dict[str, Any],
    pass_name: str,
) -> dict[str, Any]:
    """Run one public comparison and keep its answer, right or wrong."""
    old, new = root / "old", root / variant
    verdict, exit_code, findings = _public_truth(SYMBOLS[protocol.name], variant)
    operands: list[str | Path] = [old / "snapshot.json", new / "snapshot.json"]
    if route == "live":
        operands = [old / "libpilot.so", new / "libpilot.so"]
        operands += ["-H", f"old={old / 'api.h'}", "-H", f"new={new / 'api.h'}"]
        operands += _config(backend)
    path = new / f"{pass_name}-{route}.json"
    error = ""
    try:
        _check_report(path, verdict, findings, operands)
    except ValueError as problem:
        if not path.exists():
            raise
        error = str(problem)
    report = json.loads(path.read_text())
    for side, folder in (("old", "old"), ("new", variant)):
        provenance = report["input_provenance"][side]
        if (
            provenance["frontend"] != backend
            or provenance["binary_sha256"] != builds[folder]["elf_sha256"]
            or report[f"{side}_evidence_depth"] != "headers"
        ):
            raise ValueError(f"{path}: unexpected {side} provenance: {provenance}")
    changes = {(row["kind"], row["symbol"]) for row in report["changes"]}
    scope = _SCOPE["variadic" if protocol.variadic else "payload"]
    notes = [
        note
        for note in report["analysis_assurance"]["notes"]
        if any(prefix in note for prefix in _SCOPE.values())
    ]
    # The renamed shim is not a shared entry, so nothing hidden remains in it.
    wanted = 0 if variant == "visible" else 1
    if len(notes) != wanted or any(
        scope not in note or repr(SYMBOLS[protocol.name]) not in note for note in notes
    ):
        error = error or f"unexpected scope notes: {notes}"
    if (report["verdict"], report["exit"]["code"], changes) != (
        verdict,
        exit_code,
        findings,
    ):
        error = error or f"{report['verdict']}, {report['exit']['code']}, {changes}"
    return {
        "variant": variant,
        "route": route,
        "verdict": report["verdict"],
        "exit_code": report["exit"]["code"],
        "changes": sorted(map(list, changes)),
        "scope": notes,
        "expected": [verdict, exit_code, sorted(map(list, findings))],
        "error": error,
    }


def classify(row: dict[str, Any], native_break: bool, visible: bool) -> str:
    """Relate one checker answer to the measured effect on the old client.

    ``visible`` says that the header or the exports changed. A quiet report on
    an unchanged projection decides nothing about the hidden protocol, so it
    is not compatibility evidence even when the client did keep working.
    """
    gate = row["verdict"]
    if not visible:
        if gate == "NO_CHANGE":
            return "insufficient_observation" if row["scope"] else "unscoped_silence"
        return "false_positive"
    if native_break:
        return "true_positive" if gate == "BREAKING" else "false_negative"
    if gate == "BREAKING":
        return "false_positive"
    return "source_break" if gate == "API_BREAK" else "compatible"


def _checker(
    protocol: Protocol,
    root: Path,
    backend: str,
    builds: dict[str, Any],
    native: dict[str, bool],
) -> dict[str, Any]:
    """Run the full checker set and compare it with one run per projection."""
    _parallel(lambda name: _dump(root / name, backend), builds)
    variants = [name for name in builds if name != "old"]
    jobs = [(variant, route) for variant in variants for route in _ROUTES]
    rows = _parallel(
        lambda job: _check(protocol, root, *job, backend, builds, "full"), jobs
    )
    projections: dict[str, list[str]] = {}
    for variant in variants:
        key = _sha256(builds[variant]["public"])
        projections.setdefault(key, []).append(variant)
    representatives = [members[0] for members in projections.values()]
    reduced_rows = _parallel(
        lambda job: _check(protocol, root, *job, backend, builds, "reduced"),
        [(variant, route) for variant in representatives for route in _ROUTES],
    )
    answers: dict[str, list[Any]] = {}
    for row in (*rows, *reduced_rows):
        row["native_break"] = native[row["variant"]]
        row["classification"] = classify(
            row,
            native[row["variant"]],
            builds[row["variant"]]["public"] != builds["old"]["public"],
        )
        answer = [row[k] for k in ("verdict", "exit_code", "changes", "scope")]
        if answers.setdefault(row["variant"], answer) != answer:
            raise ValueError(f"{protocol.name}/{row['variant']}: runs disagree")
    disagreements = [
        [members[0], member]
        for members in projections.values()
        for member in members
        if answers[member] != answers[members[0]]
    ]
    return {
        "rows": rows,
        "reduced_run": (
            "separate pass: one representative per public projection, stored and live"
        ),
        "reduced_rows": reduced_rows,
        "projections": list(projections.values()),
        "projection_disagreements": disagreements,
        "false_positives": [
            r["variant"] for r in rows if r["classification"] == "false_positive"
        ],
        "false_negatives": [
            r["variant"]
            for r in rows
            if r["classification"] in ("false_negative", "unscoped_silence")
        ],
        "errors": [r for r in (*rows, *reduced_rows) if r["error"]],
    }


def _controls(
    protocol: Protocol,
    root: Path,
    client: Client,
    builds: dict[str, Any],
    matrix: list[int],
) -> tuple[dict[str, Any], dict[str, bool]]:
    """Run all selectors on every kept replacement and check the controls."""
    selectors = tuple(s.name for s in protocol.selectors)
    native: dict[str, bool] = {}
    seen: dict[str, set[str]] = {}
    for name in builds:
        if name == "visible":
            if not client.cannot_load(root / name):
                raise ValueError(f"{protocol.name}: the renamed export still loads")
            native[name] = True
            continue
        lines = client.observe(root / name, selectors)
        if name == "old":
            baseline(protocol.name, lines)
        seen[name] = broken(protocol.name, lines)
        native[name] = bool(seen[name])
    for name in ("control", "api_break", "addition"):
        if seen[name]:
            raise ValueError(f"{protocol.name}: {name} broke {seen[name]}")
    if builds["control"]["elf_sha256"] == builds["old"]["elf_sha256"]:
        raise ValueError(f"{protocol.name}: the control is the old binary")
    rogue = ROGUES[protocol.name]
    if seen["rogue"] != {rogue}:
        raise ValueError(f"{protocol.name}: rogue handler broke {seen['rogue']}")
    probes = {
        objective: set(schedule(protocol, objective).selectors)
        for objective in ("observations", "detection")
    }
    if any(rogue in chosen for chosen in probes.values()):
        raise ValueError(f"{protocol.name}: {rogue} is scheduled, choose another")
    left, right = WRONG_MERGES[protocol.name]
    a, b = selectors.index(left), selectors.index(right)
    separating = [
        atom
        for i, atom in enumerate(protocol.atoms)
        if (matrix[1 << i] >> a ^ matrix[1 << i] >> b) & 1
    ]
    if not separating:
        raise ValueError(f"{protocol.name}: {left} and {right} were not separated")
    return {
        "compatible": {
            "variant": "control",
            "broken": [],
            "binary_differs": True,
        },
        "rogue": {
            "selector": rogue,
            "broken_in_full_run": sorted(seen["rogue"]),
            "broken_in_schedules": {
                name: sorted(
                    broken(
                        protocol.name, client.observe(root / "rogue", sorted(chosen))
                    )
                )
                for name, chosen in probes.items()
            },
            "outcome": "model_boundary_violation",
        },
        "wrong_merge": {"pair": [left, right], "separating_atoms": separating},
        "source_break": _source_break(root),
    }, native


def _reduced(protocol: Protocol, root: Path, client: Client) -> tuple[Any, int]:
    """Observe the minimum schedule on the old and the single-atom builds."""
    chosen = schedule(protocol, "observations").selectors
    baseline(protocol.name, client.observe(root / "old", chosen))
    hits: dict[str, set[str]] = {name: set() for name in chosen}
    for i, atom in enumerate(protocol.atoms):
        lines = client.observe(root / f"atom-{i}", chosen)
        for name in broken(protocol.name, lines):
            hits[name].add(atom)
    calls = len(chosen) * (1 + len(protocol.atoms))
    return {name: sorted(atoms) for name, atoms in hits.items()}, calls


def _detection(
    protocol: Protocol, root: Path, client: Client
) -> tuple[dict[str, list[str]], int]:
    """Run only the detection schedule on each modelled replacement."""
    chosen = schedule(protocol, "detection").selectors
    variants = [
        "old",
        "control",
        *(f"atom-{i}" for i in range(len(protocol.atoms))),
        "all-atoms",
    ]
    flagged = {}
    for name in variants:
        lines = client.observe(root / name, chosen)
        if name == "old":
            baseline(protocol.name, lines)
        found = broken(protocol.name, lines)
        flagged[name] = [selector for selector in chosen if selector in found]
    return flagged, len(chosen) * len(variants)


def wrong_detections(
    protocol: Protocol, rows: list[int], flagged: dict[str, list[str]]
) -> list[str]:
    """Replacements whose detection run disagrees with the full matrix."""
    order = [s.name for s in protocol.selectors]
    chosen = schedule(protocol, "detection").selectors
    masks = {"old": 0, "control": 0, "all-atoms": len(rows) - 1}
    masks |= {f"atom-{i}": 1 << i for i in range(len(protocol.atoms))}
    if set(flagged) != set(masks):
        raise ValueError(f"{protocol.name}: incomplete detection run")
    return [
        name
        for name, mask in masks.items()
        if flagged[name] != [s for s in chosen if rows[mask] >> order.index(s) & 1]
        or bool(flagged[name]) != bool(rows[mask])
    ]


def _schedules(protocol: Protocol) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for model in CHANGE_MODELS:
        result[model] = {}
        for objective in OBJECTIVES:
            plan = schedule(protocol, objective, model)
            result[model][objective] = {
                "schedule": list(plan.selectors),
                "minimum": plan.minimum,
                "certified": plan.certified,
                "certificate": list(plan.certificate),
            }
    return result


def run_protocol(protocol: Protocol, root: Path, backend: str) -> dict[str, Any]:
    """Measure, reduce, reconstruct and check one protocol."""
    root.mkdir()
    selectors = tuple(s.name for s in protocol.selectors)
    if selectors != tuple(EXPECTED[protocol.name]):
        raise ValueError(f"{protocol.name}: client and model selectors differ")
    numbers = {s.key[-1]: s.number for s in protocol.selectors}
    facts = verify_headers(root / "facts", numbers)
    started = time.monotonic()
    builds = {
        name: build(root / name, provider(protocol.name, **options))
        for name, options in _variants(protocol).items()
    }
    client = Client(protocol.name, root / "old", root / "client")
    timings = {"kept_builds": time.monotonic() - started}

    started = time.monotonic()
    matrix = full_matrix(protocol, client, root)
    rows: list[int] = matrix["rows"]
    timings["full_matrix"] = time.monotonic() - started

    started = time.monotonic()
    hits, calls = _reduced(protocol, root, client)
    flagged, detection_calls = _detection(protocol, root, client)
    timings["reduced_calls"] = time.monotonic() - started
    scheduled = schedule(protocol, "observations").selectors
    rebuilt = reconstruct(protocol, scheduled, {n: set(a) for n, a in hits.items()})
    model = [
        _mask(selectors, (n for n, hit in predicted(protocol, change).items() if hit))
        for mask in range(1 << len(protocol.atoms))
        for change in (_changed(protocol.atoms, mask),)
    ]
    detection = schedule(protocol, "detection").selectors
    lone = lone_handlers(protocol, client, root)
    lone_expected = [1 << i for i in range(len(selectors))]
    mismatches = {
        "predicted": differences(protocol, rows, model),
        "reconstructed": differences(protocol, rows, rebuilt),
        "missed_by_detection": missed_changes(
            protocol, rows, _mask(selectors, detection)
        ),
        "detection_run": wrong_detections(protocol, rows, flagged),
        "lone_handlers": [
            name
            for name, row, wanted in zip(selectors, lone, lone_expected, strict=True)
            if row != wanted
        ],
    }
    controls, native = _controls(protocol, root, client, builds, rows)
    started = time.monotonic()
    checker = _checker(protocol, root, backend, builds, native)
    timings["checker"] = time.monotonic() - started
    changes = len(rows)
    return {
        "selectors": list(selectors),
        "atoms": list(protocol.atoms),
        "contract": {
            "passing": protocol.passing,
            "admissible": protocol.admissible,
            "observable": protocol.observable,
        },
        "unknown": [
            {"name": u.name, "reason": u.reason, "claim": "outside every claim"}
            for u in protocol.unknown
        ],
        "header_facts": facts,
        "client_sha256": client.sha256,
        "provider_sha256": {n: b["elf_sha256"] for n, b in builds.items()},
        "classes": [
            {
                "id": c.id,
                "members": list(c.members),
                "atoms": [a for a in protocol.atoms if a in c.atoms],
                "representative": c.representative,
            }
            for c in partition(protocol).classes
        ],
        "schedules": _schedules(protocol),
        "matrix": matrix,
        "lone_handlers": lone,
        "reduced_observations": hits,
        "reduced_detection": flagged,
        "mismatches": mismatches,
        "controls": controls,
        "checker": checker,
        "counts": {
            "full": {
                "library_builds": changes,
                "client_calls": changes * len(selectors),
                "checker_runs": len(checker["rows"]),
            },
            # The old library and one per atom rebuild the whole matrix. The
            # detection run also covers the control and the all-atoms build.
            "reduced": {
                "observation_builds": 1 + len(protocol.atoms),
                "observation_calls": calls,
                "detection_builds": len(flagged),
                "detection_calls": detection_calls,
                "checker_runs": len(checker["reduced_rows"]),
            },
            # One new release, all atoms unknown: which old calls to replay.
            "per_release_calls": {
                "full": len(selectors),
                "observations": len(scheduled),
                "detection": len(detection),
            },
        },
        "seconds": {name: round(value, 1) for name, value in timings.items()},
    }


def failures(result: dict[str, Any]) -> list[str]:
    """Every way in which one protocol contradicts the claims."""
    problems = [name for name, rows in result["mismatches"].items() if rows]
    checker = result["checker"]
    problems += [
        f"checker {name}"
        for name in (
            "projection_disagreements",
            "false_positives",
            "false_negatives",
            "errors",
        )
        if checker[name]
    ]
    if result["matrix"]["projections"] != 1:
        problems.append("a hidden edit changed the public projection")
    return problems


def campaign(root: Path, backend: str) -> dict[str, Any]:
    if (
        platform.system() != "Linux"
        or platform.machine() != "x86_64"
        or platform.libc_ver()[0] != "glibc"
    ):
        raise ValueError("requires Linux x86-64 glibc")
    return {
        "backend": backend,
        "protocols": {
            name: run_protocol(protocol, root / name, backend)
            for name, protocol in PROTOCOLS.items()
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--backend", choices=("castxml", "clang"), default="castxml")
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    result = campaign(root, args.backend)
    # The evidence is written before it is judged.
    (root / "summary.json").write_text(json.dumps(result, indent=1) + "\n")
    problems = {n: p for n, r in result["protocols"].items() if (p := failures(r))}
    for name, row in result["protocols"].items():
        print(name, json.dumps({k: row[k] for k in ("counts", "seconds")}))
    if problems:
        raise SystemExit(f"claims contradicted: {problems}")


if __name__ == "__main__":
    main()
