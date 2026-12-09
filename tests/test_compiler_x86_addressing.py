"""Prove GCC instruction and addressing schedules against ordered builds."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_debug_formats import GCC_VERSION
from abiforge.model.compiler_x86_addressing import PROFILES, Profile, minimum_cover
from abiforge.run.compiler_x86_addressing import replay
from abiforge.run.single_factors import run


def test_addressing_model_keeps_code_width_distinct_from_linker_emulation():
    joint, artifacts = minimum_cover(), minimum_cover(artifacts_only=True)
    assert len(joint) == len(artifacts) == len(PROFILES) == 1108
    assert len({profile.compiler for profile in PROFILES}) == 277
    assert len(set(joint.values())) == 24
    assert len(set(artifacts.values())) == 17
    code16 = Profile(("-m32", "-m16"), "-m32")
    code32 = Profile(("-m16", "-m32"), "-m16")
    assert code16.link_accepted and code32.link_accepted
    assert code16.table_relocation == "R_386_GOT32"
    assert code32.table_relocation == "R_386_GOT32X"
    assert artifacts[code16] != artifacts[code32]
    rejected = Profile(("-maddress-mode=long", "-m16"), "-mx32")
    same_error = Profile(("-m32", "-maddress-mode=long"), "-m64")
    assert rejected.rejection == same_error.rejection
    assert joint[rejected] != joint[same_error]
    assert artifacts[rejected] == artifacts[same_error]


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_x86_addressing_schedules_match_the_complete_grid(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("as", "ld.bfd", "nm", "objdump", "readelf")
    ):
        pytest.skip("requires Linux x86-64 and GNU binutils")
    for candidate in ("g++", "g++-14"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == GCC_VERSION:
            break
    else:
        pytest.skip(f"requires GCC {GCC_VERSION}")
    reference = replay(tmp_path / "reference grid", cc)
    compact = replay(tmp_path / "compiler schedule", cc, compact=True)
    artifacts = replay(tmp_path / "artifact schedule", cc, artifacts_only=True)
    assert [len(report["rows"]) for report in (reference, compact, artifacts)] == [
        1108,
        24,
        17,
    ]
    assert (
        reference["certificate"] == compact["certificate"] == artifacts["certificate"]
    )
    assert reference["controls"] == compact["controls"] == artifacts["controls"]
    cert = reference["certificate"]
    compiler_rejections = linker_rejections = 0
    linked: Counter[str] = Counter()
    for profile in PROFILES:
        row = reference["rows"][profile.name]
        joint = row["observation"]
        artifact = row["artifact_observation"]
        assert (
            joint
            == compact["rows"][cert["profile_to_representative"][profile.name]][
                "observation"
            ]
        ), profile.name
        assert (
            artifact
            == artifacts["rows"][
                cert["artifact_profile_to_representative"][profile.name]
            ]["artifact_observation"]
        ), profile.name
        old, new = artifact["original"], artifact["swapped"]
        assert old["compile"] == new["compile"]
        if profile.rejection:
            assert old["compile"]["exit"] == 1
            assert old["object"] is new["object"] is None
            assert old["link"] is new["link"] is None
            compiler_rejections += 1
        elif not profile.link_accepted:
            assert old["compile"]["exit"] == 0
            assert old["object"]["table_relocation"] == profile.table_relocation
            assert old["link"]["exit"] == new["link"]["exit"] == 1
            linker_rejections += 1
        else:
            assert old["link"] == new["link"] == {"exit": 0, "diagnostics": []}
            assert artifact["checker"]["verdict"] == "BREAKING"
            if profile.machine == "-m16":
                assert artifact["client"]["status"] == "not-run"
            elif profile.machine == "-m64":
                assert artifact["client"] == {
                    "original": {"status": "executed", "exit": 29},
                    "swapped": {"status": "executed", "exit": 43},
                }
            linked[profile.machine] += 1
            continue
        assert old["library"] is new["library"] is None
        assert artifact["client"] is artifact["checker"] is None
    assert (compiler_rejections, linker_rejections) == (392, 465)
    assert linked == {"-m16": 72, "-m32": 72, "-m64": 39, "-mx32": 68}

    def original(flags: tuple[str, ...], link: str):
        return reference["rows"][Profile(flags, link).name]["artifact_observation"][
            "original"
        ]

    mode16 = original(("-m16",), "-m32")
    mode32 = original(("-m32",), "-m16")
    assert mode16["object"]["code16gcc"] and not mode32["object"]["code16gcc"]
    assert mode16["object"]["first_instruction_bytes"] == ["66", "53"]
    assert mode32["object"]["first_instruction_bytes"] == ["53"]
    assert mode16["library"]["dynamic_relocations"] == ["R_386_RELATIVE"]
    assert mode32["library"]["dynamic_relocations"] == []
    short = original(("-mx32", "-maddress-mode=short"), "-mx32")
    long = original(("-mx32", "-maddress-mode=long"), "-mx32")
    assert short["object"]["table_relocation"] == "R_X86_64_GOTPCRELX"
    assert long["object"]["table_relocation"] == "R_X86_64_REX_GOTPCRELX"
    assert short["object"]["table_load_bytes"][0] == "8b"
    assert long["object"]["table_load_bytes"][:2] == ["48", "8b"]

    public = reference["controls"]["public_comparisons"]
    for key in ("i386_code_width_same_layout", "x32_address_width_same_layout"):
        assert public[key] == {"exit": 0, "verdict": "NO_CHANGE", "changes": []}
    for key in ("code16_reordered_layout", "x32_long_reordered_layout"):
        assert (public[key]["verdict"], public[key]["exit"]) == ("BREAKING", 4)
        assert public[key]["changes"].count("type_field_offset_changed") == 2
