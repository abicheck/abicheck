"""Check GCC indirect-branch and return schedules against independent replay."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_branch_hardening import (
    CS,
    INDIRECT,
    LARGE,
    NO_CS,
    NO_REGISTER,
    PROFILES,
    REGISTER,
    RETURN,
    Profile,
    minimum_cover,
)
from abiforge.model.compiler_cet import RETURN as CET_RETURN
from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.run.compiler_branch_hardening import replay
from abiforge.run.single_factors import run


def test_branch_hardening_model_distinguishes_effects_and_stage_refusals():
    assert len(PROFILES) == len(set(PROFILES)) == 1041
    joint = minimum_cover()
    artifacts = minimum_cover(artifacts_only=True)
    assert len(set(joint.values())) == 512
    assert len(set(artifacts.values())) == 108
    baseline_modes = (INDIRECT + "keep", RETURN + "keep")
    assert (
        artifacts[Profile((*baseline_modes, REGISTER, NO_REGISTER))]
        == artifacts[Profile()]
    )
    assert artifacts[Profile((*baseline_modes, CS, NO_CS))] == artifacts[Profile()]
    assert artifacts[Profile((CS,))] == artifacts[Profile()]
    assert joint[Profile((CS,))] != joint[Profile()]
    thunk = Profile((INDIRECT + "thunk",))
    assert artifacts[thunk] != artifacts[Profile((INDIRECT + "thunk", CS))]
    assert artifacts[thunk] == artifacts[Profile((INDIRECT + "thunk", REGISTER))]
    assert artifacts[thunk] != artifacts[Profile((INDIRECT + "thunk", *baseline_modes))]
    assert Profile((RETURN + "thunk", CET_RETURN)).conflicts
    assert Profile((RETURN + "thunk-extern", CET_RETURN)).conflicts == ()
    assert Profile((RETURN + "thunk-extern", CET_RETURN)).undefined_thunks == (
        "__x86_return_thunk",
    )
    assert Profile((INDIRECT + "thunk-extern", LARGE)).conflicts


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_branch_hardening_schedules_match_complete_reference(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm", "objdump", "readelf")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")

    reference = replay(tmp_path / "reference grid", cc)
    joint = replay(tmp_path / "compiler schedule", cc, compact=True)
    artifacts = replay(tmp_path / "artifact schedule", cc, artifacts_only=True)
    assert [len(report["rows"]) for report in (reference, joint, artifacts)] == [
        1041,
        512,
        108,
    ]
    assert reference["controls"] == joint["controls"] == artifacts["controls"]
    assert reference["certificate"] == joint["certificate"] == artifacts["certificate"]
    certificate = reference["certificate"]
    outcomes: Counter[tuple[int, int | None]] = Counter()
    for profile in PROFILES:
        row = reference["rows"][profile.name]
        compiler_rep = certificate["profile_to_representative"][profile.name]
        artifact_rep = certificate["artifact_profile_to_representative"][profile.name]
        assert row["observation"] == joint["rows"][compiler_rep]["observation"], (
            profile.name
        )
        assert (
            row["artifact_observation"]
            == artifacts["rows"][artifact_rep]["artifact_observation"]
        ), profile.name
        observed = row["artifact_observation"]
        old, new = observed["original"], observed["swapped"]
        assert old["compile"] == new["compile"]
        compiled = old["compile"]["exit"]
        linked = None if old["link"] is None else old["link"]["exit"]
        outcomes[compiled, linked] += 1
        if compiled:
            assert old["object"] is new["object"] is old["link"] is new["link"] is None
        else:
            assert linked == new["link"]["exit"]
            if linked:
                assert set(old["link"]["undefined_thunks"]) == set(
                    old["object"]["undefined_thunks"]
                )
        if compiled or linked:
            assert (
                old["library"]
                is new["library"]
                is observed["client"]
                is observed["checker"]
                is None
            )
        else:
            assert observed["checker"]["verdict"] == "BREAKING"
            assert [finding[0] for finding in observed["checker"]["findings"]].count(
                "TYPE_FIELD_OFFSET_CHANGED"
            ) == 2
            for side, score in (("original", 24), ("swapped", 34)):
                assert observed["client"][side] == {
                    "score": score,
                    "calls": {
                        "invoke": 13,
                        "invoke_selected": 18,
                        "invoke_extended": 15,
                        "finish": 9,
                    },
                }
    assert outcomes == {(0, 0): 426, (0, 1): 279, (1, None): 336}

    def original(*flags: str):
        return reference["rows"][Profile(flags).name]["artifact_observation"][
            "original"
        ]

    ordinary = original()["object"]["functions"]["invoke_selected"]
    register = original(REGISTER)["object"]["functions"]["invoke_selected"]
    assert ordinary["indirect_call_operands"] and not ordinary[
        "indirect_call_operands"
    ][0].startswith("%")
    assert register["indirect_call_operands"][0].startswith("%")
    thunk = original(INDIRECT + "thunk")["object"]
    prefixed = original(INDIRECT + "thunk", CS)["object"]
    assert thunk["functions"]["invoke_extended"]["cs_prefixed_calls"] == 0
    assert prefixed["functions"]["invoke_extended"]["cs_prefixed_calls"] == 1
    assert "__x86_indirect_thunk_r12" in prefixed["defined_thunks"]
    assert (
        original(RETURN + "thunk-inline")["object"]["functions"]["finish"][
            "inline_fences"
        ]
        == 1
    )
    assert (
        original(INDIRECT + "keep", RETURN + "thunk-inline", CET_RETURN)["compile"][
            "exit"
        ]
        == 1
    )
    external = original(INDIRECT + "keep", RETURN + "thunk-extern", CET_RETURN)
    assert external["compile"]["exit"] == 0 and external["link"]["exit"] == 1
    assert set(external["link"]["undefined_thunks"]) == {"__x86_return_thunk"}
    public = reference["controls"]["public_comparisons"]
    assert public["same_layout_with_hidden_thunks"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    breaking = public["reordered_layout_with_hidden_thunks"]
    assert (breaking["exit"], breaking["verdict"]) == (4, "BREAKING")
    assert breaking["changes"].count("type_field_offset_changed") == 2
