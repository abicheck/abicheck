"""Check GCC's RTTI and exception interaction across the full reference space."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.rtti_exception_options import minimum_cover
from abiforge.run.rtti_exception_options import replay


def test_minimum_rtti_exception_cover_requires_all_four_runtime_outcomes():
    cover = minimum_cover()
    assert len(cover) == 16
    assert Counter(p.abi() for p in cover) == {
        (True, True, True): 4,
        (True, True, False): 4,
        (True, False, True): 4,
        (False, False, False): 4,
    }
    representatives = set(cover.values())
    assert len(representatives) == 4
    assert {r.abi() for r in representatives} == {p.abi() for p in cover}
    assert all(
        profile.abi() == representative.abi()
        for profile, representative in cover.items()
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_rtti_exception_compact_replay_preserves_reference(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires native Linux x86-64")
    if not which("g++") or not which("nm"):
        pytest.skip("requires GCC and GNU nm")
    full_dir, compact_dir = tmp_path / "full", tmp_path / "compact"
    full, compact = replay(full_dir), replay(compact_dir, compact=True)
    assert full["control"] == compact["control"]
    assert full["control"]["client_typeinfo"] == "4Item"
    assert full["certificate"] == compact["certificate"]
    certificate = full["certificate"]
    mapping = certificate["profile_to_representative"]
    assert set(mapping) == set(full["rows"])
    assert set(mapping.values()) == set(compact["rows"])
    for directory, count in ((full_dir, 17), (compact_dir, 5)):
        assert len(list(directory.glob("*/libitem.so"))) == count
    for name, representative in mapping.items():
        assert (
            full["rows"][name]["observation"]
            == compact["rows"][representative]["observation"]
        ), name

    outcomes = {}
    for name, row in compact["rows"].items():
        observation = row["observation"]
        outcomes[name] = (
            "_ZTI4Item" in observation["exports"],
            observation["typeinfo_slot"],
            observation["exception"],
            observation["client_typeinfo"],
        )
    assert outcomes == {
        "rtti1-eh1-default-O0": (True, "_ZTI4Item", "caught", "4Item"),
        "rtti1-eh0-default-O0": (True, "_ZTI4Item", "returned", "4Item"),
        "rtti0-eh1-default-O0": (True, None, "caught", "4Item"),
        "rtti0-eh0-default-O0": (False, None, "returned", "_ZTI4Item"),
    }
    losses = compact["rows"]["rtti0-eh0-default-O0"]["observation"]["checker"]
    assert losses["verdict"] == "BREAKING"
    assert {f[1] for f in losses["findings"] if f[2] == "BREAKING"} == {
        "_ZTI4Item",
        "_ZTS4Item",
    }
