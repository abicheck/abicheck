"""Check the GCC codegen and link-mode reduction with full and compact runs."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_pic_pie import (
    CODEGEN_ORDERS,
    LINK_ORDERS,
    PROFILES,
    Codegen,
    Profile,
    codegen,
    minimum_cover,
)
from abiforge.run.compiler_pic_pie import replay


def test_code_generation_and_link_selection_preserve_both_last_options():
    cover = minimum_cover()
    assert len(CODEGEN_ORDERS) == 37 and len(LINK_ORDERS) == 16
    assert len(PROFILES) == len(cover) == 592
    assert len(set(cover.values())) == 15
    assert codegen(("-fPIC", "-fpie")) == Codegen(1, 1)
    assert codegen(("-fno-pie", "-fPIC")) == Codegen(2, 0)
    assert Profile((), ("-shared", "-pie")).mode == "-pie"
    assert Profile((), ("-pie", "-shared")).mode == "-shared"


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_pic_pie_full_and_compact_replays_keep_artifacts_and_clients(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU nm on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert full["controls"] == compact["controls"] == {"plain": 17, "override": 79}
    assert len(full["rows"]) == 592 and len(compact["rows"]) == 15
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name

    cases = full["rows"]
    shared = cases["fPIC--pie+shared"]["observation"]
    assert shared["compiled"]["data_relocations"] == ["R_X86_64_REX_GOTPCRELX"]
    assert shared["linked"]["data_relocations"] == ["R_X86_64_GLOB_DAT"]
    assert shared["linked"]["elf_type"] == "ET_DYN"
    assert (
        shared["linked"]["plain_client"] == 43
        and shared["linked"]["override_client"] == 79
    )
    assert shared["linked"]["checker_verdict"] == "NO_CHANGE"

    pie = cases["fPIC--shared+pie"]["observation"]
    assert pie["linked"]["elf_type"] == "ET_DYN" and pie["linked"]["pie_flag"]
    assert pie["linked"]["interpreter"] and pie["linked"]["executable_exit"] == 43
    assert cases["fPIE--no-pie"]["observation"]["linked"]["elf_type"] == "ET_EXEC"
    assert cases["fPIE--shared"]["observation"] == {
        "compiled": cases["fPIE--default"]["observation"]["compiled"],
        "linked": {"exit": 1, "diagnostic": "non-PIC data relocation in shared link"},
    }
