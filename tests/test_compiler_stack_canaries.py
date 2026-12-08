"""Verify GCC stack-canary schedules against the bounded ordered reference."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_stack_canaries import (
    ALL,
    DISABLED,
    DYNAMIC,
    ERROR,
    ERROR_ALL,
    EXPLICIT,
    NO_ERROR,
    PROFILES,
    QUIET,
    REGULAR,
    REQUESTED,
    STRONG,
    THRESHOLD,
    UNPROTECTED,
    WARN,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_stack_canaries import replay
from abiforge.run.single_factors import run


def test_stack_canary_thresholds_and_diagnostic_precedence():
    assert len(PROFILES) == len(set(PROFILES)) == 1260
    assert len(set(minimum_cover().values())) == 106
    artifact_cover = minimum_cover(artifacts_only=True)
    assert len(set(artifact_cover.values())) == 8

    assert Profile((REGULAR, f"{THRESHOLD}7")).protected_functions == (
        "fixed_seven",
        "fixed_eight",
        DYNAMIC,
        REQUESTED,
    )
    assert Profile((REGULAR, f"{THRESHOLD}8")).protected_functions == (
        "fixed_eight",
        DYNAMIC,
        REQUESTED,
    )
    assert Profile((REGULAR, f"{THRESHOLD}9")).protected_functions == (
        DYNAMIC,
        REQUESTED,
    )
    assert Profile((EXPLICIT,)).protected_functions == (REQUESTED,)
    assert UNPROTECTED not in Profile((ALL,)).protected_functions
    assert Profile((STRONG, DISABLED)).protected_functions == ()

    warning = Profile((STRONG, WARN))
    specific_error = Profile((STRONG, ERROR))
    global_error = Profile((STRONG, WARN, ERROR_ALL))
    demoted = Profile((STRONG, NO_ERROR, ERROR_ALL, WARN))
    quiet = Profile((STRONG, ERROR, QUIET))
    assert (
        warning.diagnostic_messages
        == demoted.diagnostic_messages
        == specific_error.diagnostic_messages
    )
    assert not warning.rejected and not demoted.rejected and not quiet.rejected
    assert quiet.diagnostic_messages == ()
    assert (
        specific_error.diagnostics_summary
        == "cc1: some warnings being treated as errors"
    )
    assert (
        global_error.diagnostics_summary == "cc1: all warnings being treated as errors"
    )
    assert artifact_cover[specific_error] == artifact_cover[global_error]


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_stack_canary_schedules_match_complete_reference(tmp_path: Path):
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
        1260,
        106,
        8,
    ]
    assert reference["controls"] == joint["controls"] == artifacts["controls"]
    assert reference["certificate"] == joint["certificate"] == artifacts["certificate"]
    cert = reference["certificate"]
    outcomes: Counter[tuple[int, bool]] = Counter()
    for profile in PROFILES:
        row = reference["rows"][profile.name]
        assert (
            row["observation"]
            == joint["rows"][cert["profile_to_representative"][profile.name]][
                "observation"
            ]
        ), profile.name
        assert (
            row["artifact_observation"]
            == artifacts["rows"][
                cert["artifact_profile_to_representative"][profile.name]
            ]["artifact_observation"]
        ), profile.name
        measured = row["artifact_observation"]
        before, after = measured["original"], measured["swapped"]
        diagnostics = row["observation"]["diagnostics"]
        assert diagnostics["original"] == diagnostics["swapped"]
        assert before["compile_exit"] == after["compile_exit"]
        outcomes[before["compile_exit"], bool(diagnostics["original"]["messages"])] += 1
        if before["compile_exit"]:
            assert (
                before["object"]
                is before["library"]
                is after["object"]
                is after["library"]
                is None
            )
            assert measured["client"] is measured["checker"] is None
        else:
            assert measured["checker"]["verdict"] == "BREAKING"
            client = measured["client"]
            assert (client["original"]["score"], client["swapped"]["score"]) == (24, 34)
            assert (
                client["original"]["function_results"]
                == client["swapped"]["function_results"]
            )
            assert client["original"]["function_results"][DYNAMIC] == 31

    assert outcomes == {(0, False): 972, (0, True): 140, (1, True): 148}

    def observed(*flags: str):
        return reference["rows"][Profile(flags).name]["observation"]

    vla = observed(STRONG, WARN)
    assert vla["original"]["object"]["tls_reads_by_function"][DYNAMIC] == 2
    assert vla["original"]["library"]["failure_calls_by_function"][DYNAMIC] == 1
    assert [
        (row["function"], row["severity"])
        for row in vla["diagnostics"]["original"]["messages"]
    ] == [(DYNAMIC, "warning")]
    assert (
        observed(ALL)["original"]["object"]["tls_reads_by_function"][UNPROTECTED] == 0
    )
    assert (
        observed(ALL)["original"]["object"]["tls_reads_by_function"]["plain_scalar"]
        == 2
    )

    controls = reference["controls"]
    assert set(controls["invalid_options"]) == {
        f"{THRESHOLD}0",
        f"{THRESHOLD}65537",
        "-fno-stack-protector-strong",
        "-fno-stack-protector-all",
        "-fno-stack-protector-explicit",
    }
    comparisons = controls["public_comparisons"]
    same = comparisons["same_layout_with_canaries"]
    assert (same["exit"], same["verdict"]) == (0, "COMPATIBLE_WITH_RISK")
    assert same["changes"] == [
        "imported_symbol_added",
        "needed_added",
        "runtime_floor_raised",
        "symbol_version_required_added",
    ]
    reordered = comparisons["reordered_layout_with_canaries"]
    assert (reordered["exit"], reordered["verdict"]) == (4, "BREAKING")
    assert reordered["changes"].count("type_field_offset_changed") == 2
