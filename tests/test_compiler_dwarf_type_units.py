"""Verify complete and compact GCC DWARF type-unit schedules."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_dwarf_type_units import Profile, minimum_cover
from abiforge.run.compiler_dwarf_type_units import replay


def test_type_unit_model_accounts_for_explicit_defaults_in_producer_strings():
    exact = minimum_cover()
    layout = minimum_cover(layout_only=True)
    assert len(exact) == len(layout) == 250
    assert len(set(exact.values())) == 26
    assert len(set(layout.values())) == 8
    implicit = Profile(4, (), (), ())
    explicit = Profile(4, ("-fno-debug-types-section",), ("-fmerge-debug-strings",), ())
    assert exact[implicit] != exact[explicit]
    assert layout[implicit] == layout[explicit]
    reversed_flags = Profile(
        5,
        ("-fno-debug-types-section", "-fdebug-types-section"),
        ("-fmerge-debug-strings", "-fno-merge-debug-strings"),
        ("-gno-record-gcc-switches", "-grecord-gcc-switches"),
    )
    assert reversed_flags.type_units
    assert not reversed_flags.merge_strings
    assert reversed_flags.record_switches


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_rebuild_type_unit_schedules_against_every_order_and_version(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "readelf")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "exact schedule", compact=True)
    layout = replay(tmp_path / "layout schedule", layout_only=True)
    assert full["certificate"] == compact["certificate"] == layout["certificate"]
    assert (
        full["controls"]
        == compact["controls"]
        == layout["controls"]
        == {
            "plain": 61,
            "typed": 61,
        }
    )
    assert [len(report["rows"]) for report in (full, compact, layout)] == [250, 26, 8]
    certificate = full["certificate"]
    for name, row in full["rows"].items():
        exact_rep = certificate["profile_to_representative"][name]
        layout_rep = certificate["layout_profile_to_representative"][name]
        assert row["observation"] == compact["rows"][exact_rep]["observation"], name
        assert (
            row["layout_observation"]
            == layout["rows"][layout_rep]["layout_observation"]
        ), name
        assert row["observation"]["client"] == {"original": 61, "swapped": 62}
    assert Counter(
        row["observation"]["checker"]["same_profile"]["verdict"]
        for row in full["rows"].values()
    ) == {"BREAKING": 150, "NO_CHANGE": 100}
    for version, section in ((4, ".debug_types"), (5, ".debug_info")):
        row = full["rows"][f"dwarf{version}---fdebug-types-section--default--default"]
        stages = row["layout_observation"]
        original = stages["original"]["linked"]
        swapped = stages["swapped"]["linked"]
        assert original["type_storage"] == swapped["type_storage"] == section
        assert original["type_signatures"] != swapped["type_signatures"]
        assert original["fields"] == {"left_sentinel": "0", "right_sentinel": "4"}
        assert swapped["fields"] == {"left_sentinel": "4", "right_sentinel": "0"}
        against_plain = stages["checker"]["plain"]["original"]["findings"]
        assert {
            symbol
            for kind, symbol, *_ in against_plain
            if kind == "FUNC_PARAMS_CHANGED"
        } == {
            "read_left",
            "read_right",
        }
