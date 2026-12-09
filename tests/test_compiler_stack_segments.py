"""Compare GCC split-stack and limit schedules with independent native builds."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_page_probes import CHECK
from abiforge.model.compiler_stack_segments import (
    FLOOR,
    LIMIT,
    NO_LIMIT,
    NO_SPLIT,
    PROFILES,
    REGISTER,
    SPLIT,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_stack_segments import replay
from abiforge.run.single_factors import run


def test_stack_segment_selectors_and_projections():
    assert len(PROFILES) == len(set(PROFILES)) == 864
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(set(joint.values())) == 32
    assert len(set(artifacts.values())) == 31

    bare = Profile((LIMIT,))
    split_bare = Profile((SPLIT, LIMIT))
    assert bare.rejected and split_bare.rejected
    assert artifacts[bare] == artifacts[split_bare]
    assert joint[bare] != joint[split_bare]
    assert artifacts[Profile()] == artifacts[Profile((SPLIT, NO_SPLIT))]
    assert artifacts[Profile((SPLIT,))] == artifacts[Profile((NO_SPLIT, SPLIT))]
    register = Profile((REGISTER + "r14",))
    symbol = FLOOR + "fixture_stack_floor"
    assert artifacts[register] == artifacts[Profile((REGISTER + "%r14",))]
    assert artifacts[register] == artifacts[Profile((REGISTER + "r14", NO_LIMIT))]
    assert artifacts[register] == artifacts[Profile((NO_LIMIT, REGISTER + "r14"))]
    assert Profile((REGISTER + "r14", symbol)).link_dependency == "fixture_stack_floor"
    assert Profile((symbol, REGISTER + "r14")).limit == "r14"


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_stack_segment_schedules_match_complete_reference(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm", "objdump", "prlimit", "readelf")
    ):
        pytest.skip("requires Linux x86-64, GNU binutils and prlimit")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")

    reference = replay(tmp_path / "reference grid", cc)
    compact = replay(tmp_path / "compiler schedule", cc, compact=True)
    artifacts = replay(tmp_path / "artifact schedule", cc, artifacts_only=True)
    assert [len(report["rows"]) for report in (reference, compact, artifacts)] == [
        864,
        32,
        31,
    ]
    assert reference["controls"] == compact["controls"] == artifacts["controls"]
    assert (
        reference["certificate"] == compact["certificate"] == artifacts["certificate"]
    )
    cert = reference["certificate"]
    outcomes: Counter[tuple[int, int | None]] = Counter()
    for profile in PROFILES:
        row = reference["rows"][profile.name]
        rep = cert["profile_to_representative"][profile.name]
        art = cert["artifact_profile_to_representative"][profile.name]
        assert row["observation"] == compact["rows"][rep]["observation"], profile.name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][art]["artifact_observation"]
        ), profile.name
        observed = row["artifact_observation"]
        before, after = observed["original"], observed["swapped"]
        assert before["compile"] == after["compile"]
        assert (before["link"] is None) == (after["link"] is None)
        compiled = before["compile"]["exit"]
        linked = before["link"]["exit"] if before["link"] is not None else None
        outcomes[compiled, linked] += 1
        if compiled:
            assert before["object"] is after["object"] is None
            assert before["link"] is after["link"] is None
        elif linked:
            assert before["link"]["undefined_limits"]
            assert before["object"] and after["object"]
        else:
            assert observed["checker"]["verdict"] == "BREAKING"
            assert [finding[0] for finding in observed["checker"]["findings"]].count(
                "TYPE_FIELD_OFFSET_CHANGED"
            ) == 2
            for key, score in (("original", 24), ("swapped", 34)):
                assert observed["client"][key] == {
                    "score": score,
                    "frame_results": {
                        "frame_static": 22,
                        "frame_dynamic": 28,
                        "no_frame_probe": 8,
                        "fixed_convention": 30,
                    },
                }
        if compiled or linked:
            assert before["library"] is after["library"] is None
            assert observed["client"] is observed["checker"] is None
    assert outcomes == {(0, 0): 576, (0, 1): 258, (1, None): 30}

    def provider(*flags: str):
        return reference["rows"][Profile(flags).name]["artifact_observation"][
            "original"
        ]

    split = provider(SPLIT)
    expected_helpers = {"__morestack", "__morestack_allocate_stack_space"}
    assert set(split["object"]["split_notes"]) == {
        ".note.GNU-split-stack",
        ".note.GNU-no-split-stack",
    }
    assert set(split["library"]["resolved_split_helpers"]) == expected_helpers
    assert split["library"]["frames"]["frame_dynamic"]["segment_guard_checks"] > 0
    assert split["library"]["frames"]["fixed_convention"]["segment_guard_checks"] == 0
    specific = provider(f"{CHECK}=specific", f"{REGISTER}r14")
    generic = provider(f"{CHECK}=generic", f"{REGISTER}r14")
    assert specific["object"]["frames"]["frame_static"]["limit_traps"] == 0
    assert generic["object"]["frames"]["frame_static"]["limit_traps"] == 1

    controls = reference["controls"]
    transition = controls["runtime_transition"]
    assert transition["shallow_contiguous"]["sum"] == 42
    assert not transition["shallow_contiguous"]["observed_additional_segment"]
    assert (
        transition["deep_contiguous"]["sum"] == transition["deep_split"]["sum"] == 600
    )
    assert (
        transition["deep_contiguous"]["frames"]
        == transition["deep_split"]["frames"]
        == 24
    )
    assert not transition["deep_contiguous"]["observed_additional_segment"]
    assert transition["deep_split"]["observed_additional_segment"]
    assert transition["shallow_contiguous"]["soft_stack_limit_bytes"] == 1 << 20
    assert transition["deep_split"]["soft_stack_limit_bytes"] == 1 << 20
    assert transition["deep_contiguous"]["soft_stack_limit_bytes"] == 8 << 20
    assert (
        transition["shallow_contiguous"]["sha256"]
        == transition["deep_contiguous"]["sha256"]
    )
    assert controls["runtime_dependencies"]["no_gcc_runtime"] == {
        "exit": 1,
        "undefined": sorted(expected_helpers),
    }
    assert controls["runtime_dependencies"]["static_gcc_runtime"] == {
        "exit": 1,
        "undefined": ["_Unwind_Resume", "__gcc_personality_v0"],
    }
    public = controls["public_comparisons"]
    assert public["same_layout_with_register_limit"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    added = public["same_layout_with_split_stack"]
    assert (added["exit"], added["verdict"]) == (0, "COMPATIBLE_WITH_RISK")
    assert {"needed_added", "runtime_floor_raised"} <= set(added["changes"])
    reordered = public["reordered_split_stack_layout"]
    assert (reordered["exit"], reordered["verdict"]) == (4, "BREAKING")
    assert reordered["changes"].count("type_field_offset_changed") == 2
