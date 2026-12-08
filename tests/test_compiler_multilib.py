"""Prove the x86 multilib schedule against independent compiler and linker orders."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_multilib import (
    MODE_ORDERS,
    MODES,
    PROFILES,
    Profile,
    minimum_cover,
)
from abiforge.run.compiler_multilib import replay
from abiforge.run.single_factors import run


def test_multilib_model_keeps_the_two_ordered_stage_selections():
    assert len(MODE_ORDERS) == len(set(MODE_ORDERS)) == 16
    assert len(PROFILES) == 512
    cover = minimum_cover()
    assert len(set(cover.values())) == 18
    override = Profile("c++", ("-m32", "-m64", "-mx32"), ("-mx32", "-m32"))
    assert override.compile_mode == "-mx32" and override.link_mode == "-m32"
    assert not override.link_accepted
    assert cover[override] == Profile("c++", ("-mx32",), ("-m32",))
    assert cover[Profile("c", ("-m64",), ("-m32",))] != cover[override]
    assert MODES["-m32"].bits == MODES["-mx32"].bits == 32
    assert MODES["-m32"].machine != MODES["-mx32"].machine
    assert MODES["-m32"].record_size == 20 and MODES["-mx32"].record_size == 24


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_multilib_compact_schedule_matches_the_full_build_grid(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")
    full = replay(tmp_path / "full grid", cc)
    compact = replay(tmp_path / "compact rebuild", cc, compact=True)
    assert [len(r["rows"]) for r in (full, compact)] == [512, 18]
    assert full["certificate"] == compact["certificate"]
    assert full["controls"] == compact["controls"]

    clients = full["controls"]["clients"]
    assert clients["-m64"]["kernel"] == {"status": "executed", "exit": 19}
    assert clients["-m64"]["baseline"] == {"status": "executed", "exit": 24}
    certificate = full["certificate"]["profile_to_representative"]
    accepted: Counter[str] = Counter()
    rejected = 0
    for profile in PROFILES:
        row = full["rows"][profile.name]
        assert row["stage_flags"] == {
            "compile": profile.compile_flags,
            "link": profile.link_flags,
        }
        actual = row["observation"]
        assert actual == compact["rows"][certificate[profile.name]]["observation"], (
            profile.name
        )
        old, new = actual["original"], actual["swapped"]
        assert old["link"] == new["link"], profile.name
        if profile.link_accepted:
            assert old["link"] == {"exit": 0, "diagnostics": []}
            assert actual["checker"]["verdict"] == "BREAKING"
            assert (
                old["library"]["field_offsets"]["tag"],
                new["library"]["field_offsets"]["tag"],
            ) == (0, MODES[profile.compile_mode].word_bytes)
            before = clients[profile.compile_mode]["baseline"]
            after = (
                {"status": "executed", "exit": 34}
                if before["status"] == "executed"
                else before
            )
            assert actual["client"] == {"original": before, "swapped": after}
            accepted[profile.compile_mode] += 1
        else:
            assert old["link"]["exit"] == 1
            assert old["library"] is new["library"] is None
            assert actual["checker"] is actual["client"] is None
            rejected += 1
    assert accepted == {"-m32": 50, "-m64": 72, "-mx32": 50}
    assert rejected == 340

    public = full["controls"]["public_comparisons"]
    for key in ("m32_layout", "m64_layout", "mx32_layout"):
        assert (public[key]["verdict"], public[key]["exit"]) == ("BREAKING", 4)
        assert public[key]["changes"].count("type_field_offset_changed") == 2
    assert "elf_machine_changed" in public["i386_to_x32"]["changes"]
    assert "elf_class_changed" in public["lp64_to_x32"]["changes"]
