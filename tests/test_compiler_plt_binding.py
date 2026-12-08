"""Verify the x86-64 GCC joint call and binding experiment."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_plt_binding import (
    COMPILE_ORDERS,
    LINK_ORDERS,
    PROFILES,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_option_coverage import advertised_spelling
from abiforge.run.compiler_plt_binding import replay


def test_plt_and_forwarded_binding_flags_choose_independent_states():
    cover = minimum_cover()
    assert len(COMPILE_ORDERS) == 5 and len(LINK_ORDERS) == 65
    assert len(PROFILES) == len(cover) == 325
    assert len(set(cover.values())) == 4
    profile = Profile(("-fplt", "-fno-plt"), ("wl-lazy", "xlinker-now"))
    assert not profile.uses_plt and profile.binds_now
    assert profile.link_argv == ("-Wl,-z,lazy", "-Xlinker", "-z", "-Xlinker", "now")
    assert profile.flags == ("-fplt", "-fno-plt", "-Wl,-z,lazy", "-Xlinker")
    assert (
        advertised_spelling("-Wl,-z,now", {"-Wl,<options>": ["driver"]})
        == "-Wl,<options>"
    )
    assert advertised_spelling("-Wl,", {"-Wl,<options>": ["driver"]}) is None


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_complete_binding_reference_matches_independent_compact_replay(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU nm on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact,with spaces", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert full["controls"] == compact["controls"] == {"now": 42, "lazy": 42}
    assert len(full["rows"]) == 325 and len(compact["rows"]) == 4
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name

    eager = full["rows"]["fplt+fno-plt--wl-lazy+xlinker-now"]["observation"]
    assert eager["compiled"]["import_relocations"] == ["R_X86_64_GOTPCRELX"]
    assert eager["linked"]["bind_now"]
    assert eager["linked"]["import_relocations"] == ["R_X86_64_GLOB_DAT"]
    assert eager["linked"]["client_exit"] == 43
    assert eager["linked"]["checker"]["now"]["verdict"] == "NO_CHANGE"
    lazy = full["rows"]["fno-plt+fplt--xlinker-now+wl-lazy"]["observation"]
    assert lazy["compiled"]["import_relocations"] == ["R_X86_64_PLT32"]
    assert not lazy["linked"]["bind_now"]
    assert lazy["linked"]["import_relocations"] == ["R_X86_64_JUMP_SLOT"]
    assert lazy["linked"]["client_exit"] == 43
    assert lazy["linked"]["checker"]["now"]["findings"] == [
        ("RELRO_WEAKENED", "GNU_RELRO", "COMPATIBLE_WITH_RISK")
    ]
    assert lazy["linked"]["checker"]["lazy"]["verdict"] == "NO_CHANGE"
