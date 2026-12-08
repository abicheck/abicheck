"""Verify GCC language selection, tentative definitions and data placement."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_data_storage import (
    COMMON,
    NO_COMMON,
    ZERO_IN_DATA,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_data_storage import replay
from abiforge.run.compiler_option_coverage import account_for_options


def test_data_storage_model_uses_last_selector_and_keeps_initialized_objects_strong():
    cover = minimum_cover()
    assert len(cover) == 100
    assert len(set(cover.values())) == 6
    c = Profile(("c++", "c"), (NO_COMMON, COMMON), (ZERO_IN_DATA,))
    cxx = Profile(("c", "c++"), (NO_COMMON, COMMON), (ZERO_IN_DATA,))
    assert c.argv == ("-x", "c++", "-x", "c", NO_COMMON, COMMON, ZERO_IN_DATA)
    assert not c.is_cxx and c.uses_common and cxx.is_cxx and not cxx.uses_common
    assert c.object_section(None) == "SHN_COMMON"
    assert cxx.object_section(None) == ".bss"
    assert c.object_section(0) == cxx.object_section(0) == ".data"
    assert c.object_section(41) == cxx.object_section(41) == ".data"


def test_inventory_keeps_concrete_language_selectors_and_negative_storage_flags():
    profile = Profile(("c++", "c"), (NO_COMMON, COMMON), (ZERO_IN_DATA,))
    receipt = account_for_options(
        {
            "-x": ["driver"],
            COMMON: ["common"],
            "-fzero-initialized-in-bss": ["optimizers"],
        },
        {},
        {"gcc-data-storage": {profile.name: profile.flags}},
    )
    assert receipt["counts"]["spellings_with_evidence"] == 3
    assert receipt["options"]["-x"]["interaction_profiles"] == {
        "gcc-data-storage": {"-x c++": [profile.name], "-x c": [profile.name]}
    }
    assert receipt["options"][COMMON]["interaction_profiles"] == {
        "gcc-data-storage": {NO_COMMON: [profile.name], COMMON: [profile.name]}
    }
    assert receipt["unadvertised_interaction_flags"] == {}


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_data_storage_reference_matches_independent_compact_replay(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU nm on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact with spaces", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert full["control_client_exit"] == compact["control_client_exit"] == 23
    assert full["baseline_symbols"] == compact["baseline_symbols"]
    assert len(full["rows"]) == 100 and len(compact["rows"]) == 6
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name
    assert Counter(
        case["link"]["exit"]
        for row in full["rows"].values()
        for case in row["observation"]["links"].values()
    ) == {0: 60, 1: 240}

    c = Profile(("c++", "c"), (NO_COMMON, COMMON), (ZERO_IN_DATA,))
    cxx = Profile(("c", "c++"), (NO_COMMON, COMMON), (ZERO_IN_DATA,))
    c_row = full["rows"][c.name]["observation"]
    cxx_row = full["rows"][cxx.name]["observation"]
    assert c_row["language_macros"].keys() == {"__STDC_VERSION__"}
    assert cxx_row["language_macros"].keys() == {"__cplusplus"}
    assert c_row["first_object"]["symbols"]["shared_value"]["section"] == "SHN_COMMON"
    assert c_row["first_object"]["symbols"]["zero_value"]["section"] == ".data"
    assert cxx_row["first_object"]["symbols"]["shared_value"]["section"] == ".bss"
    assert {
        name: (
            case["link"]["symbols"]["shared_value"]["section"],
            case["link"]["client_exit"],
        )
        for name, case in c_row["links"].items()
    } == {"tentative": (".bss", 7), "zero": (".data", 7), "nonzero": (".data", 48)}
    assert all(
        case["link"] == {"exit": 1, "diagnostic": "multiple definition of shared_value"}
        for case in cxx_row["links"].values()
    )
