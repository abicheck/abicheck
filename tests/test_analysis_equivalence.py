# SPDX-License-Identifier: Apache-2.0
"""The equivalence campaign must be able to fail, on reports and on real caches."""

from __future__ import annotations

import copy
import platform
import shutil
from pathlib import Path, PureWindowsPath

import pytest

from abiforge.checkers.abicheck_process import BLIND_CACHE, Answer
from abiforge.run.analysis_equivalence import (
    BASE,
    STATES,
    Campaign,
    Workspace,
    differences,
    project,
    without_run_ids,
)

REPORT = {
    "verdict": "BREAKING",
    "changes": [
        {"kind": "type_size_changed", "symbol": "R", "severity": "breaking",
         "finding_id": "aa", "canonical_finding_id": "c1", "source_location": "/w/old/r.hpp:1"},
        {"kind": "func_removed", "symbol": "f", "severity": "breaking",
         "finding_id": "bb", "canonical_finding_id": "c2", "source_location": None},
    ],
    "evidence_metrics": {"extractor.duration_seconds": 1.0, "findings": 2},
    "coverage_warnings": ["no debug info"],
    "contract_context": {"decision_receipt": {"relevance_by_finding": {"aa": "IN", "bb": "IN"}}},
}  # fmt: skip


def _different(change, *, code: int = 4) -> list[str]:
    report = copy.deepcopy(REPORT)
    change(report)
    roots = (Path("/w"), Path("/elsewhere/w"))
    return list(
        differences(
            project(Answer(4, REPORT), *roots), project(Answer(code, report), *roots)
        )
    )


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r["changes"].pop(),
        lambda r: r["changes"].append(r["changes"][0]),
        lambda r: r["changes"].reverse(),
        lambda r: r["changes"][0].update(symbol="S"),
        lambda r: r["changes"][0].update(severity="compatible"),
        lambda r: r["changes"][0].update(canonical_finding_id="c9"),
        lambda r: r.update(verdict="COMPATIBLE"),
        lambda r: r["coverage_warnings"].clear(),
        lambda r: r["evidence_metrics"].update(findings=1),
        lambda r: r["evidence_metrics"].pop("findings"),
        lambda r: r["changes"][0].update(source_location="/w/old/other.hpp:1"),
    ],
    ids=[
        "lost", "duplicated", "reordered", "other entity", "severity", "identity",
        "verdict", "coverage", "metric", "missing key", "location",
    ],
)  # fmt: skip
def test_a_changed_answer_is_a_difference(change) -> None:
    assert _different(change)


def test_the_exit_code_is_part_of_the_answer() -> None:
    assert _different(lambda r: None, code=0) == [".exit: 4 | 0"]


def test_time_and_workspace_are_not() -> None:
    def later(report) -> None:
        report["evidence_metrics"]["extractor.duration_seconds"] = 9.0
        report["changes"][0]["source_location"] = "/elsewhere/w/old/r.hpp:1"

    assert not _different(later)


@pytest.mark.parametrize("spelled", [r"D:\w\old\r.hpp:1", "D:/w/old/r.hpp:1"])
def test_either_spelling_of_a_windows_workspace_is_the_root(spelled: str) -> None:
    root = PureWindowsPath("D:/w")
    answer = project(Answer(0, {"at": spelled}), root)  # type: ignore[arg-type]
    assert answer["report"]["at"].replace("\\", "/") == "<root>/old/r.hpp:1"


def test_run_ids_are_positions_and_the_canonical_id_stays() -> None:
    moved = copy.deepcopy(REPORT)
    moved["changes"][0]["finding_id"] = "zz"
    moved["contract_context"]["decision_receipt"]["relevance_by_finding"] = {
        "bb": "IN", "zz": "IN"
    }  # fmt: skip
    a, b = (without_run_ids(Answer(4, r)) for r in (REPORT, moved))
    assert a == b
    moved["changes"][0]["canonical_finding_id"] = "c9"
    assert without_run_ids(Answer(4, moved)) != a


def test_header_edits_keep_length_and_so_defeat_a_size_check() -> None:
    kept = {
        s.name
        for s in STATES
        for n, t in s.files.items()
        if len(t) == len(BASE.get(n, ""))
    }
    assert {"transitive", "deep", "array"} <= kept


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or not shutil.which("castxml")
    or not shutil.which("g++"),
    reason="needs Linux with g++ and castxml",
)
def test_a_cache_blind_to_header_text_is_caught(tmp_path: Path) -> None:
    """Negative control on real processes: the harness sees a stale answer."""
    campaign = Campaign(tmp_path, Workspace(tmp_path / "live", "g++"))
    before, after = STATES[0], STATES[1]
    for state in (before, after):
        campaign.workspace.enter(state)
        campaign.truth[state.name] = campaign.ask(state.name, reference=True)
    for cache, prelude in (("sound", ""), ("blind", BLIND_CACHE)):
        for state in (before, after):
            campaign.workspace.enter(state)
            got = campaign.session(cache).repeated(
                campaign.workspace.arguments(), [campaign.path(cache)], prelude=prelude
            )
            campaign.expect(cache, state, got[0])
    wrong = [(c["route"], c["state"]) for c in campaign.comparisons if c["differences"]]
    assert wrong == [("blind", after.name)]
