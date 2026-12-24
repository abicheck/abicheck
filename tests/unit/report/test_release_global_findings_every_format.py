# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""A release finding that belongs to no member reaches every output format.

The verdict and exit fold findings no library owns: cross-library (bundle)
ones, the probe matrix and the release public surface. A format that walks
members only reported a clean release beside a failing exit. The matrix here
is (finding source x format); the oracle is the finding planted by the test.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner
from defusedxml.ElementTree import fromstring as xml_fromstring

from abicheck.bundle_models import BundleDiffResult, BundleFinding
from abicheck.change_registry_types import Verdict
from abicheck.checker_policy import ChangeKind
from abicheck.checker_types import DiffResult
from abicheck.cli import main
from abicheck.model import AbiSnapshot, Function, Visibility
from abicheck.model.change import Change
from abicheck.model.elf_facts import ElfMetadata
from abicheck.policy_file import PolicyFile
from abicheck.report import release_document as rd
from abicheck.report.comparison_scope import comparison_scope_terms
from abicheck.report.release_assurance_section import release_assurance_terms
from abicheck.report.release_formats import RELEASE_FORMATS
from abicheck.report.release_global_results import release_global_results
from abicheck.report.release_public_surface_section import ReleasePublicSurfaceTerms
from abicheck.report.render_release_report import render_release_text
from abicheck.serialization import snapshot_to_json
from abicheck.workflows.gate import (
    resolve_release_assurance_decision,
    resolve_scope_decision,
)

_SOURCES = {
    # source -> (planted kind, planted symbol, blocks the default gate)
    "bundle": (ChangeKind.BUNDLE_SONAME_SKEW, "planted_cohort", True),
    "bundle_risk": (ChangeKind.BUNDLE_PROVIDER_CHANGED, "planted_moved", False),
    "matrix": (ChangeKind.CXX_STANDARD_FLOOR_RAISED, "planted_floor", None),
    "public_surface": (ChangeKind.PUBLIC_NOT_EXPORTED, "planted_api", False),
}


def _evaluation(
    source: str | None, policy_file: PolicyFile | None = None
) -> rd.ReleaseEvaluation:
    kind, symbol, _ = _SOURCES[source] if source else (None, "", None)
    change = Change(kind=kind, symbol=symbol, description="why") if kind else None
    bundle = BundleDiffResult(
        old_root=Path("/old"), new_root=Path("/new"), policy_file=policy_file
    )
    matrix = None
    surface = None
    if source in ("bundle", "bundle_risk"):
        bundle.bundle_findings = [
            BundleFinding(kind=kind, symbol=symbol, description="why")
        ]
    elif source == "matrix":
        matrix = DiffResult("old", "new", "<build-config matrix>", changes=[change])
    elif source == "public_surface":
        surface = ReleasePublicSurfaceTerms(
            sides={"new": {"surface_resolvable": False}},
            missing_exports=(
                {"kind": kind.value, "symbol": symbol, "description": "why"},
            ),
            findings=(change,),
            evaluated=True,
        )
    return rd.ReleaseEvaluation(
        worst_verdict=bundle.bundle_verdict.value,
        old_dir=Path("/old"),
        new_dir=Path("/new"),
        library_results=[{"library": "liba.so", "verdict": "NO_CHANGE"}],
        scope_terms=comparison_scope_terms(resolve_scope_decision(None, None)),
        assurance_terms=release_assurance_terms(
            resolve_release_assurance_decision((), require_complete=False)
        ),
        diff_pairs=[(DiffResult("old", "new", "liba.so"), None)],
        bundle_result=bundle,
        matrix_result=matrix,
        public_surface=surface,
        effective_config=("sha256:test", {"policy.base": "strict_abi"}),
    )


def _render(ev: rd.ReleaseEvaluation, fmt: str, show_only: str | None = None) -> str:
    return render_release_text(
        fmt, rd.build_release_report(ev, show_only=show_only), demangle=False
    )


# ``oneline`` names no finding of any kind; it is covered by its count below.
@pytest.mark.parametrize("fmt", sorted(RELEASE_FORMATS - {"oneline"}))
@pytest.mark.parametrize("source", sorted(_SOURCES))
def test_every_format_names_the_finding(source: str, fmt: str) -> None:
    kind, symbol, gates = _SOURCES[source]
    text = _render(_evaluation(source), fmt).replace("\\_", "_")
    assert symbol in text
    # A passing JUnit testcase carries its symbol only, for a member's finding
    # too; the Markdown public-surface section is titled, not kind-tagged.
    if not (fmt == "junit" and not gates) and (source, fmt) != (
        "public_surface",
        "markdown",
    ):
        assert kind.value in text
    # Control: the finding is what put them there.
    assert symbol not in _render(_evaluation(None), fmt)


@pytest.mark.parametrize("source", ["bundle", "bundle_risk", "matrix"])
def test_oneline_counts_the_finding(source: str) -> None:
    assert "(1 total" in _render(_evaluation(source), "oneline")


@pytest.mark.parametrize(
    "source", [s for s, (_k, _s, gates) in _SOURCES.items() if gates is not None]
)
def test_junit_and_sarif_severity_follow_the_gate(source: str) -> None:
    _, symbol, gates = _SOURCES[source]
    ev = _evaluation(source)
    root = xml_fromstring(_render(ev, "junit"))
    assert root.get("failures") == ("1" if gates else "0")
    cases = [c for c in root.iter("testcase") if c.get("name") == symbol]
    assert len(cases) == 1
    assert (cases[0].find("failure") is not None) is gates
    results = [
        r
        for run in json.loads(_render(ev, "sarif"))["runs"]
        for r in run["results"]
        if r["properties"]["symbol"] == symbol
    ]
    assert len(results) == 1
    assert (results[0]["level"] == "error") is gates


def test_a_policy_that_accepts_the_kind_leaves_it_listed_and_passing() -> None:
    policy = PolicyFile(overrides={ChangeKind.BUNDLE_SONAME_SKEW: Verdict.COMPATIBLE})
    root = xml_fromstring(_render(_evaluation("bundle", policy), "junit"))
    assert root.get("failures") == "0"
    assert "planted_cohort" in {c.get("name") for c in root.iter("testcase")}


@pytest.mark.parametrize("fmt", ["junit", "sarif", "json"])
def test_show_filters_release_level_findings_alike(fmt: str) -> None:
    ev = _evaluation("bundle_risk")
    assert "planted_moved" not in _render(ev, fmt, show_only="breaking")
    assert "planted_moved" in _render(ev, fmt, show_only="risk")


def test_sarif_artifact_locations_are_uri_references() -> None:
    for source in _SOURCES:
        for run in json.loads(_render(_evaluation(source), "sarif"))["runs"]:
            for result in run["results"]:
                location = result["locations"][0]["physicalLocation"]
                uri = location["artifactLocation"]["uri"]
                assert not set(uri) & set("<> "), uri


def _snapshot(name: str, major: int) -> str:
    return snapshot_to_json(
        AbiSnapshot(
            library=f"lib{name}.so.{major}",
            version="1",
            functions=[
                Function(
                    name=f"{name}_f",
                    mangled=f"{name}_f",
                    return_type="int",
                    visibility=Visibility.PUBLIC,
                )
            ],
            elf=ElfMetadata(soname=f"lib{name}.so.{major}"),
        )
    )


def test_live_and_stored_runs_agree_across_formats(tmp_path: Path) -> None:
    """One member of a cohort bumps its SONAME major, the other lags: exit 4
    with no per-library break, over both operand forms."""
    for side, majors in (("old", (1, 1)), ("new", (2, 1))):
        (tmp_path / side).mkdir()
        for name, major in zip(("px_core", "px_algo"), majors, strict=True):
            (tmp_path / side / f"lib{name}.so.json").write_text(_snapshot(name, major))
    config = tmp_path / "cohort.yml"
    config.write_text("bundle: {cohorts: [libpx_]}\n")
    facts = tmp_path / "old.facts.json"

    def _run(old: Path, *extra: str) -> tuple[int, str, dict]:
        out = tmp_path / "r.xml"
        doc = tmp_path / "r.json"
        args = ["compare", str(old), str(tmp_path / "new"), "--config", str(config)]
        args += ["-o", f"junit={out}", "-o", f"json={doc}", *extra]
        result = CliRunner().invoke(main, args)
        assert result.exit_code == 4, result.output
        return result.exit_code, out.read_text(), json.loads(doc.read_text())

    for old, extra in (
        (tmp_path / "old", ("--bundle-facts-out", str(facts))),
        (facts, ()),
    ):
        _code, xml, doc = _run(old, *extra)
        assert [f["kind"] for f in doc["bundle_findings"]] == ["bundle_soname_skew"]
        failures = [f.get("message", "") for f in xml_fromstring(xml).iter("failure")]
        # The other failure is the members' own UNCONFIRMED evidence note.
        assert [m.split(":")[0] for m in failures].count("bundle_soname_skew") == 1


@pytest.mark.parametrize(
    ("kinds", "expected"),
    [
        ([ChangeKind.PUBLIC_NOT_EXPORTED], "COMPATIBLE_WITH_RISK"),
        ([ChangeKind.FUNC_ADDED], "COMPATIBLE"),
        ([ChangeKind.PUBLIC_NOT_EXPORTED, ChangeKind.FUNC_REMOVED], "BREAKING"),
    ],
)
def test_a_surface_result_states_the_verdict_of_its_findings(
    kinds: list[ChangeKind], expected: str
) -> None:
    """A result that holds findings must not say ``NO_CHANGE``."""
    findings = tuple(Change(kind=k, symbol="s", description="d") for k in kinds)
    (result,) = release_global_results(
        matrix_result=None,
        bundle_result=None,
        public_surface=ReleasePublicSurfaceTerms(findings=findings),
    )
    assert result.verdict.value == expected
