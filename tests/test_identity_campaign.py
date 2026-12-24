# SPDX-License-Identifier: Apache-2.0
"""The identity campaign's fixtures, and controls that it can fail."""

from __future__ import annotations

import shutil
import sys

import pytest

from abiforge.model.identity_fixtures import SCENARIOS
from abiforge.run import claim_campaign, identity_campaign

BY_NAME = {scenario.name: scenario for scenario in SCENARIOS}


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda s: s.name)
def test_each_rewrite_and_edit_changes_the_text(scenario):
    plain = scenario.side()
    assert scenario.side(edited=True) != plain
    assert scenario.variants()
    for variant in scenario.variants():
        assert scenario.side(variant=variant) != plain
        assert scenario.side(edited=True, variant=variant) != scenario.side(edited=True)
    assert not scenario.owner & scenario.siblings


def _run(tmp_path, name):
    return identity_campaign._run((BY_NAME[name], "gcc", tmp_path)).problems


def _falsify(monkeypatch, change):
    for module in (claim_campaign, identity_campaign):
        honest = module.to_report
        monkeypatch.setattr(
            module, "to_report", lambda r, honest=honest: change(honest(r))
        )


@pytest.mark.integration
@pytest.mark.skipif(
    not (
        sys.platform == "linux"
        and all(map(shutil.which, ("g++", "castxml", "readelf")))
    ),
    reason="needs Linux, g++, castxml and readelf",
)
class TestControls:
    def test_an_honest_report_has_no_problem(self, tmp_path):
        assert _run(tmp_path, "same_leaf_in_two_namespaces") == ()

    def test_a_finding_on_a_sibling_is_a_problem(self, tmp_path, monkeypatch):
        scenario = BY_NAME["same_leaf_in_two_namespaces"]
        (owner,), wrong = scenario.owner, sorted(scenario.siblings)[0]

        def change(report):
            text = [
                {**c, **{k: str(v).replace(owner, wrong) for k, v in c.items()
                         if isinstance(v, str)}}
                for c in report["changes"]
            ]  # fmt: skip
            return {**report, "changes": text}

        _falsify(monkeypatch, change)
        assert any("disagrees" in p for p in _run(tmp_path, scenario.name))

    def test_a_break_for_a_respelling_is_a_problem(self, tmp_path, monkeypatch):
        _falsify(monkeypatch, lambda r: {**r, "verdict": "BREAKING"})
        problems = _run(tmp_path, "forward_declaration")
        assert any(p.startswith("respell: BREAKING") for p in problems)

    @pytest.mark.parametrize("honest_reports", [0, 1, 2])
    def test_a_changed_verdict_alone_is_a_problem(
        self, tmp_path, monkeypatch, honest_reports
    ):
        """The first, the repeated and the edited variants' reports all count."""
        calls = iter(range(1000))
        _falsify(
            monkeypatch,
            lambda r: (
                r
                if not r["changes"] or next(calls) < honest_reports
                else {**r, "verdict": "NO_CHANGE"}
            ),
        )
        problems = _run(tmp_path, "forward_declaration")
        first = ("the edit is judged", "a repeated comparison", "reorder on the new")
        assert problems[0].startswith(first[honest_reports]), problems

    def test_a_wrong_type_in_one_variant_is_a_problem(self, tmp_path, monkeypatch):
        calls = iter(range(1000))

        def change(report):
            if not report["changes"] or next(calls) != 2:
                return report
            rows = [
                {**c, "new_value": "double"} if "type_changed" in c["kind"] else c
                for c in report["changes"]
            ]
            assert rows != report["changes"]
            return {**report, "changes": rows}

        _falsify(monkeypatch, change)
        problems = _run(tmp_path, "forward_declaration")
        assert problems and "on the" in problems[0]

    def test_a_report_that_differs_between_runs_is_a_problem(
        self, tmp_path, monkeypatch
    ):
        calls = iter(range(1000))
        _falsify(
            monkeypatch,
            lambda r: {**r, "changes": r["changes"][next(calls) % 2 :]},
        )
        problems = _run(tmp_path, "same_leaf_in_two_namespaces")
        assert any("repeated comparison" in p for p in problems)
