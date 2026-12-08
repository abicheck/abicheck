"""Check GCC's location-view schedules against the whole ordered grid."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_location_views import (
    ASSIGNMENT_OPTIONS,
    TRACKING_OPTIONS,
    VIEW_OPTIONS,
    Profile,
    ViewMode,
    minimum_cover,
)
from abiforge.run.compiler_location_views import replay


def test_location_view_model_separates_requested_and_emitted_settings():
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == 1000
    assert len(set(joint.values())) == 58
    assert len(set(artifacts.values())) == 26
    fallback = Profile("-O2", 4, (), (), (VIEW_OPTIONS[2],))
    separate = Profile("-O2", 4, (), (), (VIEW_OPTIONS[0],))
    assert fallback.warns_on_views and not separate.warns_on_views
    assert fallback.artifact_view == separate.artifact_view == ViewMode.SEPARATE
    assert joint[fallback] != joint[separate]
    assert artifacts[fallback] == artifacts[separate]
    deferred = Profile("-O2", 5, (TRACKING_OPTIONS[1],), (ASSIGNMENT_OPTIONS[0],), ())
    assert deferred.tracking_state == (None, None)
    assert deferred.compiler_settings[TRACKING_OPTIONS[0]] == ""
    assert deferred.artifact_view == ViewMode.ENTRY_ONLY
    inline = Profile(
        "-O0", 5, TRACKING_OPTIONS[::-1], (), (VIEW_OPTIONS[1], VIEW_OPTIONS[2])
    )
    assert inline.tracking_state == (True, True)
    assert inline.artifact_view == ViewMode.INLINE


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_rebuild_location_view_schedules_against_complete_domain(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "readelf")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compiler schedule", compact=True)
    artifacts = replay(tmp_path / "artifact schedule", artifacts_only=True)
    assert full["certificate"] == compact["certificate"] == artifacts["certificate"]
    assert full["controls"] == compact["controls"] == artifacts["controls"]
    assert [len(r["rows"]) for r in (full, compact, artifacts)] == [1000, 58, 26]
    assert full["controls"]["original_client"] == 147
    cert = full["certificate"]
    warned = 0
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
        diagnostics = observed["compiler_diagnostics"]
        assert diagnostics["original"] == diagnostics["swapped"]
        warned += bool(diagnostics["original"])
    assert warned == 150

    separate = full["rows"]["O2--dwarf5--default--default--default"]["observation"]
    inline = full["rows"][
        "O2--dwarf5--default--default---gvariable-location-views=incompat5"
    ]["observation"]
    assert separate["original"]["linked"]["separate_view_pairs"] > 0
    assert inline["original"]["linked"]["inline_view_pairs"] > 0
    assert inline["original"]["linked"]["locview_attributes"] == 0
    assert inline["swapped"]["linked"]["field_offsets"] == {"left": 4, "right": 0}
    no_tracking_profile = (
        "O2--dwarf5---fno-var-tracking--default---gvariable-location-views"
    )
    entry_only = full["rows"][no_tracking_profile]["observation"]["original"]["linked"]
    assert entry_only["entry_view_attributes"] > 0
    assert entry_only["location_ops"] == 0
    assert ".debug_loclists" not in entry_only["debug_sections"]

    public = full["controls"]["public_comparisons"]
    assert public["view_format_same_layout"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    assert public["inline_views_layout_change"]["exit"] == 4
    assert (
        public["inline_views_layout_change"]["changes"].count(
            "type_field_offset_changed"
        )
        == 2
    )
