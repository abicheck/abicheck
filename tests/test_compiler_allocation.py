"""Check the joint and ABI allocation schedules against the full GCC grid."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_allocation import (
    ALIGNED,
    NO_SIZED,
    SIZED,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_allocation import replay


def test_allocation_model_resets_alignment_with_the_bare_switch():
    cover = minimum_cover()
    abi = minimum_cover(abi_only=True)
    assert len(cover) == len(abi) == 555
    assert len(set(cover.values())) == 30 and len(set(abi.values())) == 4
    bare_last = Profile("c++11", ("-faligned-new=64", ALIGNED), (NO_SIZED, SIZED))
    numeric_last = Profile("c++11", (ALIGNED, "-faligned-new=64"), (SIZED, NO_SIZED))
    assert bare_last.default_new_alignment == 16 and bare_last.client_exit == 24
    assert numeric_last.default_new_alignment == 64 and numeric_last.client_exit == 11
    assert Profile("c++14", (), ()).uses_sized_overload


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_allocation_full_reference_matches_both_independent_schedules(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "joint schedule", compact=True)
    abi = replay(tmp_path / "ABI schedule", abi_only=True)
    assert full["certificate"] == compact["certificate"] == abi["certificate"]
    assert (
        full["controls"]
        == compact["controls"]
        == abi["controls"]
        == {
            "ordinary": 11,
            "aligned_sized": 24,
        }
    )
    assert [len(report["rows"]) for report in (full, compact, abi)] == [555, 30, 4]
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name
    for name, rep in full["certificate"]["abi_profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"]["abi"]
            == abi["rows"][rep]["observation"]["abi"]
        ), name

    observations = [row["observation"]["abi"] for row in full["rows"].values()]
    assert Counter(row["client_exit"] for row in observations) == {
        11: 131,
        12: 149,
        23: 128,
        24: 147,
    }
    assert len({row["artifact"]["sha256"] for row in observations}) == 4
    aligned = full["rows"]["c++17--default--default"]["observation"]["abi"]
    assert aligned["artifact"]["version_needs"] == [("libstdc++.so.6", "CXXABI_1.3.11")]
    assert (
        "SYMBOL_VERSION_REQUIRED_ADDED",
        "CXXABI_1.3.11",
        None,
        "libstdc++.so.6:CXXABI_1.3.11",
        "COMPATIBLE_WITH_RISK",
    ) in aligned["checker"]["ordinary"]["findings"]
    assert aligned["checker"]["aligned_sized"]["verdict"] == "NO_CHANGE"
