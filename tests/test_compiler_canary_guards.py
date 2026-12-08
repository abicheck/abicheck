"""Verify GCC canary guard address classes against all bounded command profiles."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_canary_guards import (
    GLOBAL_SYMBOL,
    GUARD,
    OFFSET,
    PROFILES,
    REGISTER,
    SYMBOL,
    Profile,
    minimum_cover,
    offset_value,
)
from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_stack_canaries import DISABLED, STRONG
from abiforge.run.compiler_canary_guards import replay
from abiforge.run.single_factors import run


def test_guard_cover_keeps_raw_compiler_values_and_normalizes_artifact_addresses():
    assert len(PROFILES) == len(set(PROFILES)) == 1486
    joint, artifacts = minimum_cover(), minimum_cover(artifacts_only=True)
    assert len(set(joint.values())) == 720
    assert len(set(artifacts.values())) == 20

    plain = Profile((STRONG,))
    explicit = Profile((STRONG, f"{GUARD}tls", f"{REGISTER}%fs", f"{OFFSET}0x28"))
    assert joint[plain] != joint[explicit]
    assert artifacts[plain] == artifacts[explicit]
    first = Profile((STRONG, f"{OFFSET}48", f"{SYMBOL}fixture_canary"))
    last = Profile((STRONG, f"{SYMBOL}fixture_canary", f"{OFFSET}48"))
    assert first in PROFILES and last in PROFILES
    assert first.dependency == "fixture_canary"
    assert artifacts[first] == artifacts[last]
    global_symbol = Profile((STRONG, f"{GUARD}global", f"{SYMBOL}fixture_canary"))
    assert global_symbol.dependency == GLOBAL_SYMBOL and global_symbol.runtime_available
    assert Profile((STRONG, DISABLED, f"{GUARD}global")).dependency == ""
    assert not Profile(
        (STRONG, f"{REGISTER}gs", f"{OFFSET}2147483647")
    ).runtime_available


@pytest.mark.parametrize(
    ("spelling", "value"),
    [
        ("0x28", 40),
        ("+40", 40),
        ("040", 32),
        ("-0x8", -8),
        ("-2147483648", -2147483648),
        ("2147483647", 2147483647),
        ("2147483648", None),
        ("-2147483649", None),
        ("not_number", None),
        ("08", None),
    ],
)
def test_compiler_guard_offset_range_and_bases(spelling, value):
    assert offset_value(spelling) == value


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_canary_guard_schedules_match_complete_reference(tmp_path: Path):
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
    compact = replay(tmp_path / "compiler schedule", cc, compact=True)
    artifacts = replay(tmp_path / "artifact schedule", cc, artifacts_only=True)
    assert [len(report["rows"]) for report in (reference, compact, artifacts)] == [
        1486,
        720,
        20,
    ]
    assert reference["controls"] == compact["controls"] == artifacts["controls"]
    assert (
        reference["certificate"] == compact["certificate"] == artifacts["certificate"]
    )
    cert = reference["certificate"]
    outcomes: Counter[tuple[str, int]] = Counter()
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
        client = observed["client"]
        assert before["strict_link"]["exit"] == after["strict_link"]["exit"]
        outcomes[client["status"], before["strict_link"]["exit"]] += 1
        if client["status"] == "link_refused":
            assert before["library"] is after["library"] is observed["checker"] is None
            assert before["strict_link"]["undefined_guards"] in (
                ["fixture_canary"],
                ["alternate_canary"],
            )
        else:
            assert observed["checker"]["verdict"] == "BREAKING"
            assert [finding[0] for finding in observed["checker"]["findings"]].count(
                "TYPE_FIELD_OFFSET_CHANGED"
            ) == 2
            if client["status"] == "executed":
                assert client["original"] == {
                    "score": 24,
                    "guard_probe_results": [14, 24],
                }
                assert client["swapped"] == {
                    "score": 34,
                    "guard_probe_results": [14, 24],
                }
            if before["strict_link"]["exit"]:
                assert before["strict_link"]["undefined_guards"] == [GLOBAL_SYMBOL]
                assert before["link_with_global_initializer"] == {"exit": 0}
                assert before["library"]["resolved_global_guard"]
    assert outcomes == {
        ("executed", 0): 641,
        ("executed", 1): 313,
        ("guard_slot_unconfigured", 0): 66,
        ("link_refused", 1): 466,
    }

    def original(*flags: str):
        row = reference["rows"][Profile(flags).name]
        return row["artifact_observation"]["original"]

    minimum = original(STRONG, f"{REGISTER}gs", f"{OFFSET}-2147483648")
    maximum = original(STRONG, f"{REGISTER}gs", f"{OFFSET}2147483647")
    assert (
        minimum["object"]["segment_operands"]["guard_probe"]
        == [("gs", -2147483648)] * 2
    )
    assert (
        maximum["library"]["segment_operands"]["guard_probe"]
        == [("gs", 2147483647)] * 2
    )
    named = original(STRONG, f"{REGISTER}gs", f"{OFFSET}48", f"{SYMBOL}fixture_canary")
    assert (
        named["object"]["segment_operands"]["guard_probe"] == [("gs", "register")] * 2
    )
    assert ("R_X86_64_REX_GOTPCRELX", "fixture_canary") in named["object"][
        "guard_and_failure_relocations"
    ]

    invalid = reference["controls"]["invalid_options"]
    assert Counter(entry["stage"] for entry in invalid.values()) == {
        "driver": 2,
        "frontend": 10,
    }
    public = reference["controls"]["public_comparisons"]
    assert public["same_layout_with_configured_gs"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "changes": [],
    }
    global_guard = public["same_layout_with_global_initializer"]
    assert (global_guard["exit"], global_guard["verdict"]) == (
        0,
        "COMPATIBLE_WITH_RISK",
    )
    assert {"elf_init_fini_changed", "runtime_floor_raised"} <= set(
        global_guard["changes"]
    )
    breaking = public["reordered_layout_with_global_initializer"]
    assert (breaking["exit"], breaking["verdict"]) == (4, "BREAKING")
    assert breaking["changes"].count("type_field_offset_changed") == 2
