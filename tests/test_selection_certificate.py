# SPDX-License-Identifier: Apache-2.0
"""S1 optimum and independent replay of finite lower bounds."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from itertools import combinations, product
from pathlib import Path
from typing import Any

import pytest

from abiforge.model.selection_certificate import check, propose
from abiforge.run.detector_audit import FAULTS, campaign
from abiforge.run.selection_certificate import certify, main, verify


@pytest.fixture
def report() -> dict[str, Any]:
    """Synthetic incidence table for exercising validation without a compiler."""
    states = list(product((False, True), (False, True), (2, 3, 4)))
    hits: dict[str, Any] = {
        k: {"stage": v, "detected_by": [], "selected_hits": []}
        for k, v in FAULTS.items()
    }
    trials = []
    for i, (a, b) in enumerate(product(states, repeat=2)):
        selected = a == (False, False, 2) and b in ((False, True, 2), (False, False, 3))
        trials.append(
            {
                "old": a,
                "new": b,
                "selected": selected,
                "raw": {"status": "pass"},
                "policy": {"status": "pass"},
                "status": "passed",
                "verdict": "NO_CHANGE" if a == b else "BREAKING",
            }
        )
        for fault, detected in {
            "missing-offset": True,
            "drop-member": a[1] != b[1],
            "swap-direction": a[1:] != b[1:],
            "omit-size": a[2] != b[2],
            "multi-edit-mask": a[0] != b[0] and a[1] != b[1],
            "policy-downgrade": a[1:] != b[1:],
        }.items():
            if detected:
                hits[fault]["detected_by"].append(i)
                if selected:
                    hits[fault]["selected_hits"].append(i)
    return {
        "compiler": "test",
        "target": "x86_64-linux-gnu",
        "backend": "castxml",
        "standard": "c17",
        "operation": "array-member-address",
        "trials": trials,
        "fault_matrix": hits,
        "lost_faults": ["multi-edit-mask"],
        "baseline": {
            "planned": 144,
            "passed": 144,
            "unknown": 0,
            "failed": 0,
            "selected": 2,
        },
        "controls": {
            name: {"matched": True, "corruption_rejected": True}
            for name in ("stale-alias", "truncate-size-16", "lost-qualifier")
        },
        "acquisition": [
            {
                "state": s,
                "check": {"status": "pass"},
                "facts": {
                    "size_bits": 8 * s[2],
                    "tag_bits": 8 * s[1],
                    "sibling_bits": 8 * (not s[1]),
                },
            }
            for s in states
        ],
    }


def test_unselected_transition_refutes_a_pool_relative_lower_bound() -> None:
    a, b, both = [((False, False, 2), (False, True, i)) for i in (2, 3, 4)]
    pool = {"x": {a}, "y": {b}}
    claim = propose(pool)
    check({a, b}, pool, claim)
    assert claim["minimum"] == 2
    full = {"x": {a, both}, "y": {b, both}}
    with pytest.raises(ValueError, match="multiple"):
        check({a, b, both}, full, claim)
    assert propose(full)["minimum"] == 1


def test_overlapping_triangle_has_no_tight_disjoint_bound() -> None:
    a, b, c = [((False, False, 2), (False, True, i)) for i in (2, 3, 4)]
    with pytest.raises(ValueError, match="no matching"):
        propose({"x": {a, b}, "y": {b, c}, "z": {a, c}})


def test_optima_against_exhaustive_subsets(report: dict[str, Any]) -> None:
    certificate = certify(report)
    verify(report, json.loads(json.dumps(certificate)))
    assert certificate["candidates"] == 144
    assert certificate["checker_transfer"] == "unproved"
    assert certificate["retain_full_matrix"] is True
    trials = report["trials"]
    pairs = [[list(r["old"]), list(r["new"])] for r in trials]
    faults = [set(row["detected_by"]) for row in report["fault_matrix"].values()]
    address = faults + [
        {
            i
            for i, (a, b) in enumerate(pairs)
            if a[axis] != b[axis] and a[3 - axis] == b[3 - axis]
        }
        for axis in (1, 2)
    ]
    pinned = address + [{i} for i, row in enumerate(trials) if row["selected"]]
    for name, hits, expected in (
        ("faults", faults, 1),
        ("faults_and_address", address, 2),
        ("pinned", pinned, 3),
    ):
        claim = certificate["objectives"][name]
        assert claim["minimum"] == claim["lower_bound"] == expected
        selected = {pairs.index(pair) for pair in claim["witnesses"]}
        assert len(selected) == expected and all(selected & h for h in hits)
        for k in range(expected):
            assert all(
                any(h.isdisjoint(rows) for h in hits)
                for rows in combinations(range(len(trials)), k)
            )


def test_mutating_empirical_hits_reopens_the_minimum(report: dict[str, Any]) -> None:
    certificate = certify(report)
    # Suppose none of the multi-edit interactions was caught when stride
    # changed too. Every remaining hit is then disjoint from omit-size.
    trials = report["trials"]
    mask = report["fault_matrix"]["multi-edit-mask"]
    mask["detected_by"] = [
        i for i in mask["detected_by"] if trials[i]["old"][2] == trials[i]["new"][2]
    ]
    with pytest.raises(ValueError, match="scope"):
        verify(report, certificate)
    assert certify(report)["objectives"]["faults"]["minimum"] == 2


def test_reordered_replay_and_stale_indices(report: dict[str, Any]) -> None:
    certificate = certify(report)
    report["trials"].reverse()
    with pytest.raises(ValueError):
        verify(report, certificate)
    for fault in report["fault_matrix"].values():
        for key in ("detected_by", "selected_hits"):
            fault[key] = [len(report["trials"]) - i - 1 for i in fault[key]]
    assert certify(report) == certificate


@pytest.mark.parametrize("bad", [-1, 144, True, 2.0, "3", None, 0])
def test_bad_or_repeated_index(report: dict[str, Any], bad: Any) -> None:
    report["fault_matrix"]["missing-offset"]["detected_by"].append(bad)
    with pytest.raises(ValueError, match="index"):
        certify(report)


@pytest.mark.parametrize(
    "path,value",
    [
        (("baseline", "passed"), 143),
        (("controls", "stale-alias", "matched"), False),
        (("controls", "truncate-size-16", "corruption_rejected"), "false"),
        (("acquisition", 0, "facts", "tag_bits"), False),
        (("acquisition", 0, "facts", "tag_bits"), None),
        (("trials", 0, "status"), "unknown"),
        (("trials", 0, "selected"), True),
        (("trials", 0, "policy", "status"), "fail"),
        (("trials", 0, "old"), [0, False, 2]),
        (("trials", 0, "old"), [False, False, 5]),
        (("fault_matrix", "multi-edit-mask", "detected_by"), []),
        (("fault_matrix", "multi-edit-mask", "selected_hits"), [1]),
        (("lost_faults",), []),
    ],
)
def test_partial_or_contradictory_reference(
    report: dict[str, Any], path: tuple[Any, ...], value: Any
) -> None:
    obj = report
    for key in path[:-1]:
        obj = obj[key]
    obj[path[-1]] = value
    with pytest.raises(ValueError):
        certify(report)


def test_duplicate_identity_control_hides_a_missing_transition(
    report: dict[str, Any],
) -> None:
    trials = report["trials"]
    trials[0] = trials[-1]
    with pytest.raises(ValueError, match="duplicate"):
        certify(report)


def test_certificate_rejects_bad_scope_coverage_and_cost(
    report: dict[str, Any],
) -> None:
    certificate = certify(report)
    with pytest.raises(ValueError, match="scope"):
        verify({**report, "compiler": "different"}, certificate)
    claim = certificate["objectives"]["faults"]
    claim["minimum"] = True
    with pytest.raises(ValueError, match="bounds"):
        verify(report, certificate)
    claim["minimum"] = 1
    claim["witnesses"] = [[[False, False, 2], [False, False, 2]]]
    with pytest.raises(ValueError, match="uncovered"):
        verify(report, certificate)
    claim["witnesses"][0][1][2] = 9
    with pytest.raises(ValueError, match="infeasible"):
        verify(report, certificate)


@pytest.mark.integration
def test_certify_compiled_replay(tmp_path: Path) -> None:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in ("gcc", "castxml", "readelf")
    ):
        pytest.skip("requires Linux x86-64 with GCC, CastXML and readelf")
    measured = campaign(tmp_path)
    claims = certify(measured)["objectives"]
    assert {name: claim["minimum"] for name, claim in claims.items()} == {
        "faults": 1,
        "faults_and_address": 2,
        "pinned": 3,
    }


def test_replay_saved_certificate(
    report: dict[str, Any],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    cert = certify(report)
    data = {
        "detector": report,
        "operation": report["operation"],
        "profile": cert["profile"],
        "selection_certificate": cert,
    }
    path = tmp_path / "audit.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["selection_certificate", str(path)])
    assert main() == 0
    output = json.loads(capsys.readouterr().out)
    assert output["minima"]["pinned"] == 3
    assert output["checker_transfer"] == "unproved"
    data["profile"] = {**cert["profile"], "standard": "other"}
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
    assert "scope mismatch" in capsys.readouterr().err


OFFLINE = (
    Path(__file__).resolve().parents[1]
    / "research/standard-space/compatibility-basis/verify.py"
)


@pytest.fixture
def audits(report: dict[str, Any]) -> list[dict[str, Any]]:
    results = []
    for standard in ("c17", "c++17"):
        detector = {**report, "standard": standard}
        cert = certify(detector)
        results.append(
            {
                "profile": cert["profile"],
                "operation": detector["operation"],
                "detector": detector,
                "selection_certificate": cert,
                "checks": dict(
                    baseline_and_controls=True,
                    seeded_faults=True,
                    selection_certificate=True,
                ),
            }
        )
    return json.loads(json.dumps(results))


def offline(
    tmp_path: Path, audits: list[dict[str, Any]]
) -> subprocess.CompletedProcess[str]:
    paths = []
    for i, data in enumerate(audits):
        path = tmp_path / f"{i}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        paths.append(str(path))
    # No checkout on sys.path, third-party packages or assert statements.
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-S",
            "-O",
            str(OFFLINE),
            "--backend",
            "castxml",
            *paths,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_offline_minima_follow_evidence_not_row_order(tmp_path, audits):
    detector = audits[1]["detector"]
    detector["trials"].reverse()
    for row in detector["fault_matrix"].values():
        for key in ("detected_by", "selected_hits"):
            row[key] = [143 - i for i in row[key]]
    # On the second profile, lose every mask hit that also changed stride.
    mask = detector["fault_matrix"]["multi-edit-mask"]
    mask["detected_by"] = [
        i
        for i in mask["detected_by"]
        if detector["trials"][i]["old"][2] == detector["trials"][i]["new"][2]
    ]
    audits[1]["selection_certificate"] = certify(detector)
    result = offline(tmp_path, audits)
    assert result.returncode == 0, result.stderr
    assert [
        json.loads(line.split(" ", 2)[2]) for line in result.stdout.splitlines()
    ] == [
        {"faults": 1, "faults_and_address": 2, "pinned": 3},
        {"faults": 2, "faults_and_address": 2, "pinned": 3},
    ]


def test_offline_finds_smaller_cover_outside_claim(tmp_path, audits):
    # Two rows together cover all six faults. A different single row also
    # does, so accepting just the supplied feasible witnesses would be wrong.
    claims = audits[1]["selection_certificate"]["objectives"]
    claims["faults"] = claims["faults_and_address"]
    result = offline(tmp_path, audits)
    assert result.returncode == 2
    assert "faults: smaller cover found" in result.stderr


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("duplicate", "144 distinct"),
        ("index", "detection rows"),
        ("missing_pin", "insufficient witness"),
        ("bound", "lower_bound disagrees"),
        ("scope", "wrong profile"),
        ("incomplete", "failed audit check"),
    ],
)
def test_offline_rejects_inconsistent_inputs(tmp_path, audits, case, reason):
    data = audits[1]
    detector = data["detector"]
    claims = data["selection_certificate"]["objectives"]
    if case == "duplicate":
        detector["trials"][0] = detector["trials"][1]
    elif case == "index":
        detector["fault_matrix"]["missing-offset"]["detected_by"][0] = False
    elif case == "missing_pin":
        claims["pinned"] = claims["faults_and_address"]
    elif case == "bound":
        claims["faults"]["lower_bound"] = True
    elif case == "scope":
        audits[1] = audits[0]
    else:
        data["checks"]["baseline_and_controls"] = False
    result = offline(tmp_path, audits)
    assert result.returncode == 2
    assert reason in result.stderr
