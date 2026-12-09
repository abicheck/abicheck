"""Validate the complete bounded dialect sweep and its two cover sizes."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_cxx_dialects import (
    DIALECTS,
    PROFILES,
    Dialect,
    active_dialect,
    minimum_cover,
    profile_name,
)
from abiforge.run.compiler_cxx_dialects import GCC_VERSION, replay
from abiforge.run.single_factors import run


def test_all_concrete_dialects_and_ordered_pairs_have_representatives():
    cover = minimum_cover()
    assert len(DIALECTS) == 29
    assert len(PROFILES) == len(set(PROFILES)) == len(cover) == 842
    assert len(set(cover.values())) == 14
    assert all(
        active_dialect(profile) == active_dialect(rep) for profile, rep in cover.items()
    )
    assert active_dialect(("-std=gnu++26", "-ansi")) == Dialect(199711, True)
    assert active_dialect(("-ansi", "-std=gnu++26")) == Dialect(202400, False)
    assert active_dialect(("-std=c++2a",)) == active_dialect(("-std=c++20",))


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_gcc_dialect_reference_and_independent_rebuild_match(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "nm"
    ):
        pytest.skip("requires GNU nm on Linux x86-64")
    for candidate in ("g++-14", "g++"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")
    full = replay(tmp_path / "full", cc)
    compact = replay(tmp_path / "compact", cc, compact=True)
    assert full["certificate"] == compact["certificate"]
    assert full["controls"] == compact["controls"]
    assert full["controls"]["-std=c++17"]["output"] == ["17", "18"]
    assert full["controls"]["-std=c++20"]["output"] == ["20", "18"]
    assert len(full["rows"]) == 842 and len(compact["rows"]) == 14
    assert full["certificate"]["minimum_abi_replacements"] == 2
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name
        abi_rep = full["certificate"]["abi_profile_to_representative"][name]
        assert (
            full["rows"][name]["observation"]["abi"]
            == compact["rows"][abi_rep]["observation"]["abi"]
        ), name

    rows = full["rows"]
    iso = rows[profile_name(("-std=gnu++26", "-ansi"))]["observation"]
    gnu = rows[profile_name(("-ansi", "-std=gnu++26"))]["observation"]
    assert iso["macros"] == {"__cplusplus": "199711L", "__STRICT_ANSI__": "1"}
    assert gnu["macros"] == {"__cplusplus": "202400L", "__cpp_char8_t": "202207L"}
    assert iso["gnu_typeof_exit"] == 1 and gnu["gnu_typeof_exit"] == 0
    assert iso["abi"]["exports"] == ["_Z13dialect_probec", "release_id"]
    assert gnu["abi"]["exports"] == ["_Z13dialect_probeDu", "release_id"]
    assert (
        iso["abi"]["clients"]["_Z13dialect_probeDu"]["execution"]["missing_symbol"]
        == "_Z13dialect_probeDu"
    )
    assert (
        gnu["abi"]["clients"]["_Z13dialect_probec"]["checker"]["verdict"] == "BREAKING"
    )
