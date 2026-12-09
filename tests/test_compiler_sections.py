"""Verify section placement independently from linker reachability."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_sections import (
    DATA_SWITCHES,
    DEAD_DATA,
    DEAD_FUNCTION,
    FUNCTION_SWITCHES,
    GC_SWITCHES,
    ROOT_ORDERS,
    Profile,
    Root,
    minimum_cover,
)
from abiforge.run.compiler_option_coverage import advertised_spelling
from abiforge.run.compiler_sections import replay


def test_section_model_keeps_rooted_sections_and_last_collection_switch():
    cover = minimum_cover()
    assert len(ROOT_ORDERS) == 13
    assert len(cover) == 1625
    assert len(set(cover.values())) == 9
    profile = Profile(
        FUNCTION_SWITCHES[::-1],
        (DATA_SWITCHES[0],),
        GC_SWITCHES[::-1],
        (Root("xlinker", DEAD_FUNCTION),),
    )
    assert profile.object_sections[DEAD_FUNCTION] == ".text.dead_fn"
    assert profile.object_sections[DEAD_DATA] == ".data.dead_data"
    assert profile.removed_symbols == (DEAD_DATA,)
    assert profile.link_argv == (
        "-Wl,--no-gc-sections",
        "-Wl,--gc-sections",
        "-Xlinker",
        "--undefined=dead_fn",
    )
    flag = "-Xlinker --undefined=dead_fn"
    assert flag in profile.flags
    assert advertised_spelling(flag, {"-Xlinker": ["driver"]}) == "-Xlinker"
    assert (
        advertised_spelling("-Xlinker --undefined=", {"-Xlinker": ["driver"]}) is None
    )


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_section_reference_matches_independent_compact_replay(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact, with spaces", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert full["control_client_exit"] == compact["control_client_exit"] == 17

    rows = full["rows"]
    assert len(rows) == 1625 and len(compact["rows"]) == 9
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert rows[name]["observation"] == compact["rows"][rep]["observation"], name
    observations = [row["observation"] for row in rows.values()]
    assert len({row["compiled"]["sha256"] for row in observations}) == 4
    assert len({row["linked"]["sha256"] for row in observations}) == 4
    assert Counter(
        tuple(row["linked"]["removed_input_sections"]) for row in observations
    ) == {
        (): 1513,
        (".text.dead_fn",): 52,
        (".data.dead_data",): 52,
        (".data.dead_data", ".text.dead_fn"): 8,
    }
    assert {row["client_exit"] for row in observations} == {17}
    assert {row["checker_verdict"] for row in observations} == {"NO_CHANGE"}
