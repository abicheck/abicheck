"""Prove the GCC code-model schedules against the complete reference domain."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_code_models import PROFILES, Profile, minimum_cover
from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.run.compiler_code_models import replay
from abiforge.run.single_factors import run


def test_code_model_projection_keeps_only_observable_threshold_differences():
    joint, artifacts = minimum_cover(), minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == len(PROFILES) == 1456
    assert len(set(joint.values())) == 79
    assert len(set(artifacts.values())) == 29
    earlier = Profile(
        "-m64",
        ("-mcmodel=large", "-mcmodel=medium"),
        ("-mlarge-data-threshold=32", "-mlarge-data-threshold=31"),
        ("-fno-pic",),
    )
    at_size = Profile(
        "-m64", ("-mcmodel=medium",), ("-mlarge-data-threshold=32",), ("-fno-pic",)
    )
    small = Profile("-m64", ("-mcmodel=small",), (), ("-fno-pic",))
    assert earlier.large_data and earlier.text_relocations and not earlier.link_rejected
    assert at_size.link_rejected and not at_size.large_data
    assert artifacts[at_size] == artifacts[small]
    assert joint[at_size] != joint[small]
    assert Profile("-m32", ("-mcmodel=32",), (), ("-fPIC",)).compile_errors == (
        "cc1: error: code model 32 does not support PIC mode",
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_code_model_schedules_match_the_complete_grid(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm", "readelf")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")
    reference = replay(tmp_path / "reference grid", cc)
    compact = replay(tmp_path / "compiler schedule", cc, compact=True)
    artifacts = replay(tmp_path / "artifact schedule", cc, artifacts_only=True)
    assert [len(r["rows"]) for r in (reference, compact, artifacts)] == [1456, 79, 29]
    assert reference["controls"] == compact["controls"] == artifacts["controls"]
    assert (
        reference["certificate"] == compact["certificate"] == artifacts["certificate"]
    )
    cert = reference["certificate"]
    counts: Counter[str] = Counter()
    textrel = 0
    for profile in PROFILES:
        row = reference["rows"][profile.name]
        joint, artifact = row["observation"], row["artifact_observation"]
        assert (
            joint
            == compact["rows"][cert["profile_to_representative"][profile.name]][
                "observation"
            ]
        ), profile.name
        assert (
            artifact
            == artifacts["rows"][
                cert["artifact_profile_to_representative"][profile.name]
            ]["artifact_observation"]
        ), profile.name
        old, new = artifact["original"], artifact["swapped"]
        assert old["compile"] == new["compile"], profile.name
        if old["compile"]["exit"]:
            assert old["object"] is new["object"] is None
            assert old["link"] is new["link"] is None
            counts["compile"] += 1
        elif old["link"]["exit"]:
            assert old["object"]["text_relocations"]["model_values"] == "R_X86_64_32S"
            assert old["link"] == new["link"]
            counts["link"] += 1
        else:
            assert old["library"]["dt_textrel"] == new["library"]["dt_textrel"]
            assert artifact["checker"]["verdict"] == "BREAKING"
            textrel += old["library"]["dt_textrel"]
            if profile.machine == "-m64":
                assert artifact["client"] == {
                    "original": {"status": "executed", "exit": 33},
                    "swapped": {"status": "executed", "exit": 57},
                }
            counts[profile.machine] += 1
            continue
        assert old["library"] is new["library"] is None
        assert artifact["client"] is artifact["checker"] is None
    assert counts == {"compile": 690, "link": 140, "-m32": 18, "-m64": 550, "-mx32": 58}
    assert textrel == 104

    def original(model: str, threshold: int, positioning: str):
        profile = Profile(
            "-m64",
            (f"-mcmodel={model}",),
            (f"-mlarge-data-threshold={threshold}",),
            (positioning,),
        )
        return reference["rows"][profile.name]["artifact_observation"]["original"]

    below = original("medium", 31, "-fno-pic")
    equal = original("medium", 32, "-fno-pic")
    assert below["object"]["data_sections"] == {
        "model_values": ".ldata",
        "model_empty": ".lbss",
    }
    assert below["library"]["dt_textrel"]
    assert equal["object"]["data_sections"] == {
        "model_values": ".data",
        "model_empty": ".bss",
    }
    assert equal["library"] is None and equal["link"]["exit"] == 1
    large = original("large", 31, "-fPIC")
    assert large["object"]["text_relocations"] == {
        "model_helper": "R_X86_64_PLTOFF64",
        "model_values": "R_X86_64_GOT64",
        "model_empty": "R_X86_64_GOT64",
    }
    public = reference["controls"]["public_comparisons"]
    assert public["medium_threshold_same_layout"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    for key in ("large_pic_reordered_layout", "medium_textrel_reordered_layout"):
        assert (public[key]["exit"], public[key]["verdict"]) == (4, "BREAKING")
        assert public[key]["changes"].count("type_field_offset_changed") == 2
