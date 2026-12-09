"""Compare the minimal LTO diagnostic schedule with the complete reference."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_lto_diagnostics import (
    ERROR,
    NO_ERROR,
    NO_REPORT,
    NO_WARN,
    REPORT,
    REPORT_WPA,
    WARN,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_lto_diagnostics import replay


def test_lto_warning_promotion_enables_the_diagnostic_in_order():
    cover = minimum_cover()
    assert len(cover) == 4250
    assert len(set(cover.values())) == 11
    assert Profile(True, (), (), (NO_WARN, ERROR), ()).severity == "error"
    assert Profile(True, (), (), (ERROR, NO_WARN), ()).severity == "quiet"
    assert Profile(True, (), (), (NO_WARN, NO_ERROR), ()).severity == "quiet"
    assert Profile(True, (), (), (ERROR, NO_ERROR), ()).severity == "warning"
    assert Profile(True, (), (), (ERROR, WARN), ()).severity == "error"
    assert Profile(True, (REPORT,), (), (), ()).report_phases == ("WPA", "LTRANS")
    assert Profile(True, (REPORT,), (), (ERROR,), ()).report_phases == ("WPA",)
    assert Profile(True, (NO_REPORT,), (REPORT_WPA,), (), ()).report_phases == ("WPA",)


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_lto_diagnostics_reference_matches_independent_compact_replay(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact with spaces", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert full["objects"] == compact["objects"]
    assert full["control_client_exit"] == compact["control_client_exit"] == 44
    assert full["odr_help_status"] == compact["odr_help_status"]
    assert [entry["status"] for entry in full["odr_help_status"]] == ["[ignored]"] * 5
    assert len(full["rows"]) == 4250 and len(compact["rows"]) == 11
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name

    observations = [row["observation"] for row in full["rows"].values()]
    assert Counter(row["diagnostics"]["severity"] for row in observations) == {
        "quiet": 2750,
        "warning": 875,
        "error": 625,
    }
    accepted = [row for row in observations if row["exit"] == 0]
    assert len(accepted) == 3625 and len({row["sha256"] for row in accepted}) == 2
    assert {row["client_exit"] for row in accepted} == {44}
    assert {row["checker_verdict"] for row in accepted} == {"NO_CHANGE"}

    suppressed = Profile(True, (REPORT,), (), (ERROR, NO_WARN), ())
    promoted = Profile(True, (REPORT,), (), (NO_WARN, ERROR), ())
    accepted_probe = full["rows"][suppressed.name]["observation"]
    rejected_probe = full["rows"][promoted.name]["observation"]
    assert accepted_probe["reports"]["headings"] == ["WPA", "WPA", "LTRANS", "LTRANS"]
    assert rejected_probe["reports"]["headings"] == ["WPA", "WPA"]
    assert rejected_probe["diagnostics"]["diagnostic_option"] == ERROR
    assert rejected_probe["diagnostics"]["symbol"] == "hidden_slot"
    assert rejected_probe["diagnostics"]["declared_types"] == (
        "long unsigned int",
        "unsigned char",
    )
    assert rejected_probe["exit"] == 1
