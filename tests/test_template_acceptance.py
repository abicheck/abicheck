# SPDX-License-Identifier: Apache-2.0
"""Compare stored header facts against unchanged clients compiled on both sides."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abicheck.compare.concept_constraints import diff_concept_constraint_tables
from abicheck.model import AbiSnapshot
from abicheck.policy.analysis_assurance._concepts import concept_constraint_findings
from abicheck.tu_fragment import TuFragment
from abicheck.tu_merge import merge_fragments
from abiforge.run.header_coverage import Profile
from abiforge.run.template_acceptance import _CASES, main, run_case


@pytest.mark.integration
@pytest.mark.parametrize("name", list(_CASES))
def test_template_acceptance_matches_compiler(name: str, tmp_path: Path) -> None:
    clang = shutil.which("clang++")
    if not clang:
        pytest.skip("requires Clang C++20")
    result = run_case(_CASES[name], Profile(clang), tmp_path)
    assert result["matches"], result


def test_template_acceptance_checkpoints_selected_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    case = "assertion_changes_macro_trait"
    calls = []

    def capture(recipe, profile, out):
        calls.append((recipe, profile.context))
        out.mkdir(parents=True)
        return {"matches": True}

    monkeypatch.setattr("abiforge.run.template_acceptance.run_case", capture)
    monkeypatch.setattr(
        sys, "argv", ["acceptance", str(tmp_path), "--dpcpp", "dpcpp", "--case", case]
    )
    assert main() == 0
    assert calls == [(_CASES[case], phase) for phase in (None, "host", "device")]
    expected = {"matches": True}
    for phase in ("cpu", "host", "device"):
        assert (
            json.loads((tmp_path / phase / case / "receipt.json").read_bytes())
            == expected
        )
    assert json.loads((tmp_path / "receipt.json").read_bytes()) == {
        phase: {case: expected} for phase in ("cpu", "host", "device")
    }


def test_legacy_constraint_table_does_not_claim_assertion_additions() -> None:
    old = {"template sdk::Foo": "conj:"}
    new = {
        **old,
        "static_assert:observed": "1",
        "static_assert sdk::Foo": '{"normalized predicate":"sizeof(T) > 1"}',
    }
    assert not diff_concept_constraint_tables(old, new)
    prior = AbiSnapshot(library="sdk", version="1", cxx_concept_constraints=old)
    current = AbiSnapshot(library="sdk", version="2", cxx_concept_constraints=new)
    (gap,) = concept_constraint_findings(prior, current)
    assert gap.side == "old"
    assert "did not inventory" in gap.reason
    old["static_assert:observed"] = "1"
    (change,) = diff_concept_constraint_tables(old, new)
    assert (change.kind.value, change.symbol, change.old_value, change.new_value) == (
        "static_assert_changed",
        "sdk::Foo",
        None,
        "sizeof(T) > 1",
    )


def test_manifest_merge_carries_agreeing_constraints_and_declines_conflicts() -> None:
    common = {"static_assert:observed": "1", "template sdk::Read": "conj:x"}
    assertion = {"static_assert sdk::Reader": '{"fingerprint":"N > 0"}'}
    first = TuFragment(tu_name="read", cxx_concept_constraints=common)
    second = TuFragment(
        tu_name="reader", cxx_concept_constraints={**common, **assertion}
    )
    merged = merge_fragments([first, second]).cxx_concept_constraints
    assert merged == {**common, **assertion}
    conflict = TuFragment(
        tu_name="other",
        cxx_concept_constraints={**common, "template sdk::Read": "conj:y"},
    )
    assert merge_fragments([first, conflict]).cxx_concept_constraints is None


@pytest.mark.integration
def test_c_static_assert_is_visible_in_saved_public_headers(tmp_path: Path) -> None:
    import json
    import subprocess

    from tests._abicheck_subprocess import abicheck_command

    clang = shutil.which("clang")
    if not clang:
        pytest.skip("requires Clang C11")
    snapshots = []
    for side, condition in (("old", ">= 4"), ("new", ">= 2")):
        root = tmp_path / side
        root.mkdir()
        header = root / "api.h"
        header.write_text(f'_Static_assert(sizeof(int) {condition}, "int width");\n')
        output = root / "snapshot.json"
        run = subprocess.run(
            abicheck_command(
                "dump",
                "-H",
                header,
                "-o",
                output,
                "--set",
                "compile.frontend=clang",
                "--set",
                f"compile.compiler={clang}",
                "--set",
                "compile.lang=c",
                "--set",
                "compile.std=c11",
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        assert run.returncode == 0, run.stderr
        snapshots.append(output)
    report = tmp_path / "compare.json"
    run = subprocess.run(
        abicheck_command("compare", *snapshots, "-o", f"json={report}"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    (finding,) = json.loads(report.read_text())["changes"]
    assert finding["kind"] == "static_assert_changed"
    assert finding["old_value"] == "sizeof(int) >= 4"
    assert finding["new_value"] == "sizeof(int) >= 2"
