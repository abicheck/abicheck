"""Check the coverage certificate against real GCC subprocesses and artifacts."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_intermediate_files import PROFILES, Profile, minimum_cover
from abiforge.run.compiler_intermediate_files import replay
from abiforge.run.compiler_option_coverage import account_for_options


def test_ordered_file_profiles_keep_each_mode_and_last_explicit_location():
    cover = minimum_cover()
    assert len(PROFILES) == len(set(PROFILES)) == 325
    assert set(cover) == set(PROFILES)
    assert Counter(profile.stage for profile in set(cover.values())) == {
        "ET_DYN": 6,
        "preprocessed": 3,
        "assembly": 5,
        "ET_REL": 6,
        "none": 5,
    }
    options = ("-pipe", "-save-temps=obj", "-save-temps", "-save-temps=cwd")
    assert cover[Profile((), options)] == Profile((), ("-pipe", "-save-temps=cwd"))
    assert cover[Profile((), options[::-1])] == Profile((), ("-pipe", "-save-temps"))
    assert cover[Profile((), ("-save-temps=cwd", "-save-temps"))] == Profile(
        (), ("-save-temps=cwd",)
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_real_intermediate_files_and_transport_match_compact_replay(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "g++"
    ):
        pytest.skip("requires GCC on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact", compact=True)
    assert full["control_client_value"] == compact["control_client_value"] == 17
    assert full["certificate"] == compact["certificate"]
    assert len(full["rows"]) == 325 and len(compact["rows"]) == 25
    for name, representative in full["certificate"][
        "profile_to_representative"
    ].items():
        observation = full["rows"][name]["observation"]
        assert observation == compact["rows"][representative]["observation"], name
        if "out/product" in observation["valid"]["files"]:
            assert observation["continuation"] == {
                "client_value": 43,
                "checker_verdict": "NO_CHANGE",
            }
        else:
            assert "continuation" not in observation

    rows = compact["rows"]
    assert rows["link"]["observation"]["valid"]["assembler_input"] == "temporary-file"
    piped = rows["link+pipe"]["observation"]
    assert (
        piped["valid"]["assembler_input"]
        == piped["malformed"]["assembler_input"]
        == "pipe"
    )
    assert piped["malformed"]["files"] == {}
    saved = rows["link+pipe+save-temps=cwd"]["observation"]
    assert saved["valid"]["assembler_input"] == "retained-file"
    assert saved["valid"]["pipe_ignored_warning"]
    assert saved["malformed"]["assembler_input"] == "none"
    assert saved["malformed"]["files"] == {
        "product-probe.ii": "preprocessed",
        "product-probe.s": "incomplete-assembly",
    }
    syntax = rows["fsyntax-only+save-temps"]["observation"]
    assert (
        syntax["valid"]["files"]
        == syntax["malformed"]["files"]
        == {
            "out/product-probe": "empty",
            "out/product-probe.ii": "preprocessed",
        }
    )
    assert syntax["valid"]["exit"] == 0 and syntax["malformed"]["exit"] == 1

    campaign = {
        "gcc-intermediate-files": {
            name: row["flags"] for name, row in full["rows"].items()
        }
    }
    evidence = account_for_options({"-save-temps=<arg>": ["driver"]}, {}, campaign)
    assert set(
        evidence["options"]["-save-temps=<arg>"]["interaction_profiles"][
            "gcc-intermediate-files"
        ]
    ) == {"-save-temps=cwd", "-save-temps=obj"}
