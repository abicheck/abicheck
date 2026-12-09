"""Exercise GCC warning severity as well as the linked and rejected outputs."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.warning_option_interactions import (
    PROFILES,
    REPRESENTATIVES,
    minimum_cover,
)
from abiforge.run.warning_option_interactions import replay


def test_warning_model_covers_every_distinct_ordered_command():
    cover = minimum_cover()
    assert len(cover) == len({p.flags() for p in PROFILES}) == 20
    assert Counter(p.diagnostic() for p in cover) == {None: 8, "warning": 5, "error": 7}
    assert {p.diagnostic() for p in REPRESENTATIVES} == {None, "warning", "error"}
    assert all(p.diagnostic() == rep.diagnostic() for p, rep in cover.items())


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_warning_compact_replay_preserves_diagnostic_and_artifact(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "g++"
    ):
        pytest.skip("requires GCC on Linux x86-64")
    full_dir, compact_dir = tmp_path / "full", tmp_path / "compact"
    full, compact = replay(full_dir), replay(compact_dir, compact=True)
    assert full["clean_control_sha256"] == compact["clean_control_sha256"]
    assert full["certificate"] == compact["certificate"]
    mapping = full["certificate"]["profile_to_representative"]
    assert set(mapping) == set(full["rows"])
    assert set(mapping.values()) == set(compact["rows"])
    for directory, controls, products in ((full_dir, 20, 13), (compact_dir, 3, 2)):
        assert len(list(directory.glob("*/clean/libwarning_probe.so"))) == controls
        assert len(list(directory.glob("*/unused/libwarning_probe.so"))) == products
    for name, representative in mapping.items():
        assert (
            full["rows"][name]["observation"]
            == compact["rows"][representative]["observation"]
        ), name
    observed = {name: row["observation"] for name, row in compact["rows"].items()}
    assert observed["warn0-error0-error-first"]["result"] == "linked"
    assert observed["warn0-error0-error-first"]["diagnostic"] is None
    assert observed["warn1-error1-no-error-first"]["diagnostic"] == "warning"
    assert observed["warn1-error1-no-error-first"]["checker"] == "NO_CHANGE"
    assert observed["warn0-error0-error-last"] == {
        "diagnostic": "error",
        "result": "rejected",
    }
