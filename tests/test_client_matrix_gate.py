# SPDX-License-Identifier: Apache-2.0
"""Matrix gate, shared matrix loader and per-library profile selection."""

from __future__ import annotations

import itertools
import json
from pathlib import Path

import pytest
import yaml

from abicheck.workflows.client_gate import (
    APPROVED_BREAK,
    BLOCKED_BREAK,
    FAILED,
    PASS,
    evaluate_matrix,
)
from abicheck.workflows.client_matrix_spec import ClientMatrixError, load_client_matrix
from abicheck.workflows.release_profile_selection import (
    ProfileSelectionError,
    select_release_profiles,
)

LIBS = frozenset({"libcpu.so", "libsycl.so"})


def _report(path: Path, code: int, verdicts: dict[str, str], **extra: object) -> None:
    contributions = {"compatibility_contribution": code if code in (2, 4) else 0}
    contributions.update(extra.pop("contributions", {}))  # type: ignore[arg-type]
    worst = "BREAKING" if "BREAKING" in verdicts.values() else "COMPATIBLE"
    path.write_text(
        json.dumps(
            {
                "verdict": worst,
                "exit": {"code": code, "reasons": [], **contributions},
                "run_outcome": {"scope": "complete", "operational": "none"},
                "libraries": [
                    {"library": k, "verdict": v} for k, v in verdicts.items()
                ],
                **extra,
            }
        )
    )


# Each client state: (exit code, writer) -> expected status (strict, approved).
CLEAN = (0, {"libcpu.so": "COMPATIBLE", "libsycl.so": "NO_CHANGE"})
BREAK = (4, {"libcpu.so": "BREAKING", "libsycl.so": "NO_CHANGE"})
API = (2, {"libcpu.so": "API_BREAK", "libsycl.so": "NO_CHANGE"})
MISSING_LIB = (0, {"libcpu.so": "COMPATIBLE"})
BREAK_AND_INCOMPLETE = "break+incomplete"
CRASHED = "crashed"
STATES = {
    "clean": (PASS, PASS),
    "break": (BLOCKED_BREAK, APPROVED_BREAK),
    "api": (BLOCKED_BREAK, APPROVED_BREAK),
    "missing_lib": (FAILED, FAILED),
    BREAK_AND_INCOMPLETE: (FAILED, FAILED),
    CRASHED: (FAILED, FAILED),
}


def _write(state: str, path: Path) -> int:
    if state == CRASHED:
        return 125  # the worker died before writing JSON
    if state == BREAK_AND_INCOMPLETE:
        _report(
            path,
            4,
            BREAK[1],
            contributions={"incomplete_scope_contribution": 1},
        )
        return 4
    code, verdicts = {"clean": CLEAN, "break": BREAK, "api": API}.get(
        state, MISSING_LIB
    )
    _report(path, code, verdicts)
    return code


@pytest.mark.parametrize("states", list(itertools.product(STATES, repeat=2)))
@pytest.mark.parametrize("allow", [False, True])
def test_matrix_gate_over_every_pair_of_client_states(tmp_path, states, allow):
    names = ["gcc", "clang"]
    codes = [_write(s, tmp_path / f"{n}.json") for n, s in zip(names, states)]
    gate = evaluate_matrix(
        names, codes, tmp_path, dict.fromkeys(names, LIBS), allow_breaking=allow
    )
    expected = [STATES[s][1 if allow else 0] for s in states]
    assert [c.status for c in gate.clients] == expected
    # Oracle: the matrix passes only when no client failed and every break is approved.
    passes = all(s in (PASS, APPROVED_BREAK) for s in expected)
    assert (gate.code == 0) == passes
    if any(s == FAILED for s in expected):
        assert gate.status == FAILED and gate.code >= 1
    # Approval never rewrites what a report says.
    for name, state in zip(names, states):
        if state not in (CRASHED,):
            data = json.loads((tmp_path / f"{name}.json").read_text())
            assert data["exit"]["code"] == codes[names.index(name)]


def test_unreadable_or_mismatched_report_fails(tmp_path):
    (tmp_path / "a.json").write_text("{not json")
    _report(tmp_path / "b.json", 0, dict.fromkeys(LIBS, "COMPATIBLE"))
    gate = evaluate_matrix(
        ["a", "b"], [4, 4], tmp_path, dict.fromkeys("ab", LIBS), allow_breaking=True
    )
    assert [c.status for c in gate.clients] == [FAILED, FAILED]
    assert "report exit code does not match process exit 4" in gate.clients[1].problems


def test_loader_does_not_require_the_baseline_for_capture(tmp_path):
    (tmp_path / "sdk.yml").write_text("release: {libraries: {}}")
    matrix = tmp_path / "m.yml"
    matrix.write_text(
        yaml.safe_dump(
            {
                "config": "sdk.yml",
                "clients": {
                    "native-gcc": {
                        "baseline": "new.zip",
                        "profile-map": {"native-clang": "native-gcc"},
                    }
                },
            }
        )
    )
    with pytest.raises(ClientMatrixError, match="baseline"):
        load_client_matrix(matrix)
    spec = load_client_matrix(matrix, require_baselines=False)
    assert spec.clients[0].baseline == tmp_path / "new.zip"
    assert spec.clients[0].profile_map == (("native-clang", "native-gcc"),)


def test_profile_map_only_replaces_libraries_with_that_profile():
    libraries = {
        **{f"cpu{i}.so": {"profiles": ["native-clang"]} for i in range(4)},
        "dpc.so": {"profiles": ["sycl"]},
        "params_dpc.so": {"profiles": ["sycl"]},
        "plain.so": {},
    }
    for target in ("native-gcc", "castxml-clang"):
        selected = select_release_profiles(libraries, {"native-clang": target})
        assert {k for k, v in selected.items() if v[1] == target} == {
            f"cpu{i}.so" for i in range(4)
        }
        assert selected["dpc.so"] == selected["params_dpc.so"] == ("sycl", "sycl")
        assert "plain.so" not in selected
    with pytest.raises(ProfileSelectionError, match="not assigned"):
        select_release_profiles(libraries, {"native-gcc": "x"})


@pytest.mark.parametrize(
    ("expected", "reported", "status"),
    [
        # One member under either spelling is one library.
        ({"libcpu.so"}, "libcpu.so.1", PASS),
        ({"libcpu.so.1"}, "libcpu.so", PASS),
        ({"libcpu.so.1.2"}, "libcpu.so.1", PASS),
        ({"libcpu.so"}, "libcpu.so", PASS),
        # A different library is still not compared.
        ({"libcpu.so"}, "libother.so.1", FAILED),
    ],
)
def test_gate_matches_libraries_by_release_identity(
    tmp_path, expected, reported, status
):
    from abicheck.workflows.client_gate import evaluate_client

    report = tmp_path / "c.json"
    _report(report, 0, {reported: "COMPATIBLE"})
    gate = evaluate_client("c", 0, report, frozenset(expected))
    assert gate.status == status
    if status == FAILED:
        assert gate.problems == (f"library {next(iter(expected))} not compared",)
