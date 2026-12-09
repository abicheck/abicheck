"""Validate GCC's statement, inline and view-reset schedules end to end."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_line_markers import (
    INLINE_OPTIONS,
    RESET_OPTIONS,
    STATEMENT_OPTIONS,
    Profile,
    minimum_cover,
)
from abiforge.model.compiler_location_views import VIEW_OPTIONS
from abiforge.run.compiler_line_markers import replay


def test_line_marker_model_keeps_warnings_outside_the_artifact_projection():
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == 1500
    assert len(set(joint.values())) == 132
    assert len(set(artifacts.values())) == 26
    base = Profile("-O0", 5, (), (), (), ())
    ignored = Profile(
        "-O0", 5, (VIEW_OPTIONS[1],), (), (INLINE_OPTIONS[0],), (RESET_OPTIONS[0],)
    )
    assert ignored.warns_on_inline and ignored.warns_on_reset
    assert joint[base] != joint[ignored]
    assert artifacts[base] == artifacts[ignored]
    ordered = Profile(
        "-O2", 5, (), STATEMENT_OPTIONS[::-1], INLINE_OPTIONS, RESET_OPTIONS[::-1]
    )
    assert ordered.artifact_policy.statements
    assert ordered.artifact_policy.internal_reset
    assert not ordered.artifact_policy.inline


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_rebuild_line_marker_schedules_against_complete_domain(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "readelf")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compiler schedule", compact=True)
    artifacts = replay(tmp_path / "artifact schedule", artifacts_only=True)
    assert full["certificate"] == compact["certificate"] == artifacts["certificate"]
    assert full["controls"] == compact["controls"] == artifacts["controls"]
    assert [len(r["rows"]) for r in (full, compact, artifacts)] == [1500, 132, 26]
    assert full["controls"]["original_client"] == 147
    cert = full["certificate"]
    warnings: Counter[int] = Counter()
    for name, row in full["rows"].items():
        joint_rep = cert["profile_to_representative"][name]
        artifact_rep = cert["artifact_profile_to_representative"][name]
        assert row["observation"] == compact["rows"][joint_rep]["observation"], name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][artifact_rep]["artifact_observation"]
        ), name
        observed = row["observation"]
        assert observed["client"] == {"original": 147, "swapped": 144}
        assert observed["checker"]["verdict"] == "BREAKING"
        assert (
            observed["compiler_diagnostics"]["original"]
            == observed["compiler_diagnostics"]["swapped"]
        )
        warnings[len(observed["compiler_diagnostics"]["original"])] += 1
    assert warnings == {0: 964, 1: 472, 2: 64}

    original = full["rows"]["O2--dwarf5--default--default--default--default"][
        "observation"
    ]["original"]["linked"]
    reset = full["rows"][
        "O2--dwarf5--default--default--default---ginternal-reset-location-views"
    ]["observation"]["original"]["linked"]
    no_inline = full["rows"][
        "O2--dwarf5--default--default---gno-inline-points--default"
    ]["observation"]["original"]["linked"]
    assert original["zero_view_pairs"] == 3 and original["location_view_pairs"] == 6
    assert reset["zero_view_pairs"] == 0 and reset["location_view_pairs"] == 3
    assert original["inline_entry_pcs"] == no_inline["inline_entry_pcs"] == 1
    assert original["inline_entry_views"] == 1 and no_inline["inline_entry_views"] == 0
    assert original["statement_rows"] == 11 and no_inline["statement_rows"] == 10
    public = full["controls"]["public_comparisons"]
    assert public["reset_same_layout"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    assert public["no_statement_markers_layout_change"]["exit"] == 4
    assert (
        public["no_statement_markers_layout_change"]["changes"].count(
            "type_field_offset_changed"
        )
        == 2
    )
