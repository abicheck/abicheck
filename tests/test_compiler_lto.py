"""Verify GCC LTO object forms and independent linking routes."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_lto import (
    FAT,
    LINK_LTO,
    LTO,
    NO_LTO,
    NO_PLUGIN,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_lto import replay
from abiforge.run.compiler_option_coverage import advertised_spelling


def test_lto_model_distinguishes_plain_enable_from_the_job_count():
    assert len(LINK_LTO) == 17
    cover = minimum_cover()
    assert len(cover) == 2125
    assert len(set(cover.values())) == 13
    native = Profile((LTO,), (FAT,), (NO_LTO, "-flto=2"), ())
    plugin = Profile((LTO,), (FAT,), (NO_LTO, LTO), ())
    fallback = Profile((LTO,), (FAT,), ("-flto=2", LTO), (NO_PLUGIN,))
    rejected = Profile((LTO,), (), ("-flto=2", LTO), (NO_PLUGIN,))
    assert (
        native.object_format == plugin.object_format == fallback.object_format == "fat"
    )
    assert native.link_route == "native"
    assert plugin.link_route == "plugin" and plugin.wpa_option == "-fwpa"
    assert fallback.link_route == "collect2" and fallback.wpa_option == "-fwpa=2"
    assert rejected.link_route == "rejected"
    assert advertised_spelling("-flto=2", {"-flto=": ["common"]}) == "-flto="


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_lto_reference_matches_independent_compact_replay(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact with spaces", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert full["control_client_exit"] == compact["control_client_exit"] == 44
    assert len(full["rows"]) == 2125 and len(compact["rows"]) == 13
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name

    observations = [row["observation"] for row in full["rows"].values()]
    assert len({row["compiled"]["api"]["sha256"] for row in observations}) == 4
    links = [row["linked"] for row in observations]
    assert Counter(link["exit"] for link in links) == {0: 1813, 1: 312}
    accepted = [link for link in links if link["exit"] == 0]
    assert len({link["sha256"] for link in accepted}) == 3
    assert {link["client_exit"] for link in accepted} == {44}
    assert {link["checker_verdict"] for link in accepted} == {"NO_CHANGE"}

    native = Profile((LTO,), (FAT,), (NO_LTO, "-flto=2"), ())
    plugin = Profile((LTO,), (FAT,), (NO_LTO, LTO), ())
    fallback = Profile((LTO,), (FAT,), ("-flto=2", LTO), (NO_PLUGIN,))
    assert full["rows"][native.name]["observation"]["linked"]["internal_mix_symbol"]
    assert full["rows"][plugin.name]["observation"]["linked"]["trace"] == {
        "plugin_loaded": True,
        "wrapper_executed": True,
        "plugin_resolution_file": True,
        "wpa_options": ["-fwpa"],
        "ltrans_invocations": 1,
    }
    assert full["rows"][fallback.name]["observation"]["linked"]["trace"] == {
        "plugin_loaded": False,
        "wrapper_executed": True,
        "plugin_resolution_file": False,
        "wpa_options": ["-fwpa=2"],
        "ltrans_invocations": 1,
    }
