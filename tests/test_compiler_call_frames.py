"""Verify GCC callers, bridge register saves and stack probes against full replay."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_call_frames import (
    ACCUMULATE,
    FRAME,
    LEAF,
    PROBE,
    PROFILES,
    PUSH,
    XLOGUES,
    Profile,
    minimum_cover,
)
from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.run.compiler_call_frames import replay
from abiforge.run.single_factors import run


def test_call_frames_model_preserves_forced_options_and_leaf_only_policy():
    assert len(PROFILES) == len(set(PROFILES)) == 1113
    joint, artifacts = minimum_cover(), minimum_cover(artifacts_only=True)
    assert len(set(joint.values())) == 48
    assert len(set(artifacts.values())) == 22

    context = {
        "push": (PUSH[0],),
        "xlogues": (XLOGUES[1],),
        "probe": (PROBE[0],),
        "frame": (FRAME[0],),
        "leaf": (LEAF[1],),
    }
    warned = Profile(accumulate=ACCUMULATE, **context)
    quiet = Profile(accumulate=ACCUMULATE[::-1], **context)
    assert warned.accumulates_arguments and warned.probe_warning
    assert quiet.accumulates_arguments and not quiet.probe_warning
    assert joint[warned] != joint[quiet]
    assert artifacts[warned] == artifacts[quiet]

    only_leaf = Profile(frame=(FRAME[1],), leaf=(LEAF[0],))
    assert only_leaf.compiler_settings[FRAME[0]]
    assert only_leaf.omits_leaf_frame_only and not only_leaf.omits_general_frame
    assert artifacts[only_leaf] != artifacts[Profile()]


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_call_frame_schedules_match_complete_reference(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm", "objdump")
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
    assert [len(r["rows"]) for r in (reference, compact, artifacts)] == [1113, 48, 22]
    assert reference["controls"] == compact["controls"] == artifacts["controls"]
    assert (
        reference["certificate"] == compact["certificate"] == artifacts["certificate"]
    )
    cert = reference["certificate"]
    counts: Counter[tuple[int, bool]] = Counter()
    for profile in PROFILES:
        row = reference["rows"][profile.name]
        observed, artifact = row["observation"], row["artifact_observation"]
        assert (
            observed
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
        warnings = observed["compiler_warnings"]
        assert (
            warnings["original"]
            == warnings["swapped"]
            == observed["compiler"]["warnings"]
        )
        status = old["link"]["exit"]
        assert status == new["link"]["exit"], profile.name
        counts[status, bool(warnings["original"])] += 1
        if status:
            assert artifact["client"] is artifact["checker"] is None
            for side in (old, new):
                assert side["library"] is None
                assert "___chkstk_ms" in side["object"]["undefined_helpers"]
                assert (
                    sum(
                        "undefined reference" in line
                        for line in side["link"]["diagnostics"]
                    )
                    == 3
                )
        else:
            assert artifact["checker"]["verdict"] == "BREAKING"
            before, after = (
                artifact["client"]["original"],
                artifact["client"]["swapped"],
            )
            assert (before["score"], after["score"]) == (24, 34)
            for side in (before, after):
                assert (
                    side["stack_arguments"],
                    side["bridge_registers"],
                    side["leaf"],
                    side["large_frame"],
                ) == (334, 37, 16, 7)
    assert counts == {(0, False): 678, (1, False): 258, (1, True): 177}

    def proof(profile: Profile):
        return reference["rows"][profile.name]["artifact_observation"]["original"]

    pushes = proof(Profile())
    stores = proof(Profile(push=(PUSH[1],)))
    assert pushes["object"]["outgoing_argument_pushes"] == 6
    assert pushes["object"]["outgoing_argument_stores"] == 0
    assert stores["object"]["outgoing_argument_pushes"] == 0
    assert stores["object"]["outgoing_argument_stores"] == 6
    leaf = proof(Profile(frame=(FRAME[1],), leaf=(LEAF[0],)))
    assert leaf["object"]["frame_pointers"] == {"call_frame": True, "leaf_frame": False}
    framed_bridge = proof(Profile(frame=(FRAME[1],), xlogues=(XLOGUES[0],)))
    assert set(framed_bridge["object"]["undefined_helpers"]) == {
        "__sse_resms64fx_12",
        "__sse_savms64f_12",
    }
    assert set(framed_bridge["object"]["undefined_helpers"]) <= set(
        framed_bridge["library"]["linked_helpers"]
    )

    public = reference["controls"]["public_comparisons"]
    for key in ("outgoing_stores_same_layout", "bridge_helpers_same_layout"):
        assert public[key] == {"exit": 0, "verdict": "NO_CHANGE", "changes": []}
    breaking = public["bridge_helpers_reordered_layout"]
    assert (breaking["verdict"], breaking["exit"]) == ("BREAKING", 4)
    assert breaking["changes"].count("type_field_offset_changed") == 2
