"""Prove GCC CET schedules against the native and LTO reference domains."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_cet import (
    BRANCH,
    CF,
    CHECK,
    FULL,
    LTO_PROFILES,
    MANUAL,
    NATIVE_PROFILES,
    NONE,
    RETURN,
    SHADOW,
    LtoProfile,
    NativeProfile,
    lto_cover,
    native_cover,
)
from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.run.compiler_cet import replay
from abiforge.run.single_factors import run


def test_cet_profiles_follow_accumulated_bits_and_ordered_lto_inputs():
    assert len(NATIVE_PROFILES) == len(set(NATIVE_PROFILES)) == 499
    assert len(LTO_PROFILES) == len(set(LTO_PROFILES)) == 162
    assert len(set(native_cover().values())) == 32
    assert len(set(native_cover(artifacts_only=True).values())) == 12
    assert len(set(lto_cover().values())) == 98
    assert len(set(lto_cover(artifacts_only=True).values())) == 26
    assert (
        NativeProfile((BRANCH, RETURN)).bits
        == NativeProfile((RETURN, BRANCH)).bits
        == 3
    )
    assert NativeProfile((BRANCH, NONE, RETURN)).bits == 2
    assert NativeProfile((CHECK, BRANCH, RETURN)).bits == 11
    assert NativeProfile((CHECK, NONE)).bits == 8
    assert (
        NativeProfile((BRANCH, CHECK)).artifact_key
        == NativeProfile((BRANCH,)).artifact_key
    )
    assert (
        NativeProfile((BRANCH, CHECK)).joint_key != NativeProfile((BRANCH,)).joint_key
    )
    assert (
        LtoProfile((CF,), (FULL,), True).joint_key
        == LtoProfile((FULL,), (FULL,), True).joint_key
    )
    assert LtoProfile().joint_key == LtoProfile((NONE,), (NONE,)).joint_key
    assert LtoProfile((BRANCH,), (RETURN,), True).rejects
    assert not LtoProfile((BRANCH,), (RETURN,)).rejects
    assert LtoProfile((FULL,), (BRANCH, RETURN), True).mismatch == ("full", "branch")
    assert not LtoProfile((BRANCH, RETURN), (BRANCH,), True).rejects


def _gcc() -> str:
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm", "objdump", "readelf")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            return cc
    pytest.skip(f"requires GCC {GCC_VERSION}")


def _verify(work: Path, cc: str, *, lto: bool):
    reference = replay(work / "reference grid", cc, lto=lto)
    joint = replay(work / "compiler schedule", cc, lto=lto, compact=True)
    artifacts = replay(work / "artifact schedule", cc, lto=lto, artifacts_only=True)
    assert [len(report["rows"]) for report in (reference, joint, artifacts)] == (
        [162, 98, 26] if lto else [499, 32, 12]
    )
    assert reference["controls"] == joint["controls"] == artifacts["controls"]
    assert reference["certificate"] == joint["certificate"] == artifacts["certificate"]
    cert = reference["certificate"]
    for profile in LTO_PROFILES if lto else NATIVE_PROFILES:
        row = reference["rows"][profile.name]
        before = cert["profile_to_representative"][profile.name]
        after = cert["artifact_profile_to_representative"][profile.name]
        assert row["observation"] == joint["rows"][before]["observation"], profile.name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][after]["artifact_observation"]
        ), profile.name
        artifact = row["artifact_observation"]
        if artifact["original"]["library"] is None:
            assert (
                artifact["swapped"]["library"]
                is artifact["client"]
                is artifact["checker"]
                is None
            )
        else:
            assert artifact["checker"]["verdict"] == "BREAKING"
            assert [entry[0] for entry in artifact["checker"]["findings"]].count(
                "TYPE_FIELD_OFFSET_CHANGED"
            ) == 2
            for side, score in (("original", 24), ("swapped", 34)):
                assert artifact["client"][side] == {
                    "score": score,
                    "calls": {
                        "ordinary_entry": 5,
                        "opted_in_entry": 7,
                        "opted_out_entry": 9,
                        "peer_entry": 13,
                    },
                }
    return reference


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_native_cet_schedules_match_complete_reference(tmp_path: Path):
    reference = _verify(tmp_path, _gcc(), lto=False)

    def original(*flags: str):
        row = reference["rows"][NativeProfile(flags).name]
        return row["observation"]["compiler_settings"], row["artifact_observation"][
            "original"
        ]

    check_flags, check = original(BRANCH, CHECK)
    assert check_flags["macros"]["__CET__"] == "9"
    assert check["library"]["gnu_x86_features"] == ["IBT"]
    _, manual = original(BRANCH, MANUAL, SHADOW)
    assert manual["library"]["endbr64_entries"] == ["opted_in_entry"]
    assert manual["object"]["shadow_pointer_reads"] == 1
    _, returns = original(RETURN)
    assert returns["object"]["gnu_x86_features"] == ["SHSTK"]
    assert returns["object"]["endbr64_entries"] == []
    assert len(returns["compiler_warnings"]) == 1
    public = reference["controls"]["public_comparisons"]
    assert public["same_layout_with_ibt"] == {
        "exit": 0,
        "verdict": "COMPATIBLE",
        "changes": ["cet_protection_improved"],
    }
    assert (
        public["reordered_ibt_layout"]["changes"].count("type_field_offset_changed")
        == 2
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_lto_cet_schedules_match_complete_reference(tmp_path: Path):
    reference = _verify(tmp_path, _gcc(), lto=True)
    rows = reference["rows"]
    status = Counter()
    for profile in LTO_PROFILES:
        row = rows[profile.name]
        native = row["artifact_observation"]["original"]
        inputs = row["observation"]["compiler_inputs"]["original"]
        assert inputs["linker_plugin_invoked"] is True
        for slot, role in (("first", "provider"), ("second", "peer")):
            assert ".gnu.lto_.opts" in inputs[slot]["lto_sections"]
            assert len(inputs[slot]["serialized_options_sha256"]) == 64
            assert len(row["input_object_sha256"]["original"][role]) == 64
        status[inputs["link_check"], native["link"]["exit"]] += 1
    assert status == {(False, 0): 81, (True, 0): 13, (True, 1): 68}
    no_notes = rows[LtoProfile((BRANCH,), (RETURN,)).name]["artifact_observation"][
        "original"
    ]["library"]
    assert no_notes["gnu_x86_features"] == []
    assert "peer_entry" in no_notes["endbr64_entries"]
    reversed_pair = rows[LtoProfile((RETURN,), (BRANCH,)).name]["artifact_observation"][
        "original"
    ]["library"]
    assert reversed_pair["gnu_x86_features"] == []
    assert reversed_pair["endbr64_entries"] == []
    checked = rows[LtoProfile((BRANCH,), (RETURN,), True).name]["artifact_observation"][
        "original"
    ]
    assert "mismatching values (branch, return)" in checked["link"]["diagnostics"][0]
    assert checked["library"] is None
    same_bits = rows[LtoProfile((FULL,), (BRANCH, RETURN), True).name]
    assert (
        "mismatching values (full, branch)"
        in same_bits["artifact_observation"]["original"]["link"]["diagnostics"][0]
    )
    public = reference["controls"]["public_comparisons"]
    assert public["same_layout_with_checked_ibt"] == {
        "exit": 0,
        "verdict": "COMPATIBLE",
        "changes": ["cet_protection_improved"],
    }
    assert (
        public["reordered_checked_ibt_layout"]["changes"].count(
            "type_field_offset_changed"
        )
        == 2
    )
