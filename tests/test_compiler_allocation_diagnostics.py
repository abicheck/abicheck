"""Compare GCC allocation diagnostics and accepted builds against both covers."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_allocation_diagnostics import (
    AlignedProfile,
    SizedProfile,
    minimum_cover,
)
from abiforge.run.compiler_allocation_diagnostics import replay


def test_allocation_diagnostics_distinguish_level_and_specific_promotion():
    exact = minimum_cover()
    summary = minimum_cover(exact=False)
    assert len(exact) == len(summary) == 1106
    assert len(set(exact.values())) == 30 and len(set(summary.values())) == 19
    aligned = AlignedProfile(
        "-faligned-new=16", ("-Werror=aligned-new=all", "-Wno-error")
    )
    assert aligned.diagnostics == (("error", "Owned"),)
    demoted = AlignedProfile(
        "-fno-aligned-new", ("-Waligned-new=all", "-Wno-error=aligned-new=")
    )
    assert demoted.diagnostics == (("warning", "Item"), ("warning", "Owned"))
    sized = SizedProfile(
        "ordinary", ("-fno-sized-deallocation",), ("-Werror=sized-deallocation",)
    )
    assert not sized.diagnostics


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_allocation_diagnostics_match_independent_compact_schedules(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact path", compact=True)
    summary = replay(tmp_path / "summary path", summary=True)
    assert full["certificate"] == compact["certificate"] == summary["certificate"]
    assert (
        full["control_client_exit"]
        == compact["control_client_exit"]
        == summary["control_client_exit"]
        == 12
    )
    for report in (full, compact, summary):
        assert [row["flag"] for row in report["invalid_options"]] == [
            "-Werror=aligned-new",
            "-Werror=aligned-new=",
        ]
    assert [len(report["rows"]) for report in (full, compact, summary)] == [
        1106,
        30,
        19,
    ]
    rows = full["rows"]
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert rows[name]["observation"] == compact["rows"][rep]["observation"], name
    for name, rep in full["certificate"]["summary_profile_to_representative"].items():
        actual = {k: v for k, v in rows[name]["observation"].items() if k != "stderr"}
        expected = {
            k: v
            for k, v in summary["rows"][rep]["observation"].items()
            if k != "stderr"
        }
        assert actual == expected, name

    observations = [row["observation"] for row in rows.values()]
    assert Counter(
        obs["diagnostics"][0][0] if obs["diagnostics"] else "quiet"
        for obs in observations
    ) == {
        "quiet": 830,
        "warning": 110,
        "error": 166,
    }
    accepted = [obs for obs in observations if obs["compile_exit"] == 0]
    assert {obs["checker_verdict"] for obs in accepted} == {"NO_CHANGE"}
    assert {obs["client_exit"] for obs in accepted} == {11, 12, 15, 16, 24}
    assert len({obs["library_sha256"] for obs in accepted}) == 9

    general = AlignedProfile("-fno-aligned-new", ("-Waligned-new=all", "-Werror"))
    specific = AlignedProfile("-fno-aligned-new", ("-Werror=aligned-new=all",))
    assert rows[general.name]["observation"]["stderr"].endswith(
        "all warnings being treated as errors\n"
    )
    assert rows[specific.name]["observation"]["stderr"].endswith(
        "some warnings being treated as errors\n"
    )
