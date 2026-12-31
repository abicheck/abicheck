# SPDX-License-Identifier: Apache-2.0
"""Check layout, construction phase, and stripped virtual-base slot evidence."""

from pathlib import Path
from shutil import which

import pytest

from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_virtual_subobjects import compare_slots, replay


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
def test_sysv_cxx_virtual_subobjects_native(tmp_path: Path, compiler: str) -> None:
    if not native_glibc_version() or not which(compiler):
        pytest.skip(f"requires glibc SysV AMD64 and {compiler}")
    assert replay(tmp_path / "virtual", compiler) == {
        "profiles": 243,
        "observations": 4408,
    }


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
def test_sysv_cxx_virtual_base_slot_reorder_at_l0(
    tmp_path: Path, compiler: str
) -> None:
    if not native_glibc_version() or not all(which(t) for t in (compiler, "strip")):
        pytest.skip(f"requires glibc SysV AMD64, {compiler} and strip")
    result = compare_slots(tmp_path / "slots", compiler)
    old, new = (result["native"][case] for case in ("old", "new"))
    assert old[:2] == new[:2] and old[4:] == new[4:]
    assert new[2:4] == old[2:4][::-1]
    assert new[4] == new[3] != new[2]

    def diagnostic(report):
        return [
            (
                change["symbol"],
                change["old_value"],
                change["new_value"],
                change["description"],
            )
            for change in report["changes"]
            if change["kind"] == "virtual_base_offset_changed"
        ]

    reports = result["reports"]
    breaking = reports["new", "elf.so"]
    assert breaking["verdict"] == "BREAKING"
    assert set(breaking["evidence_tiers"]) == {"elf"}
    anchored = diagnostic(breaking)
    assert len(anchored) == 1 and anchored[0][:3] == ("Direct", "V0, V1", "V1, V0")
    assert diagnostic(reports["new", "debug.so"]) == anchored
    assert diagnostic(reports["control", "elf.so"]) == []
    assert diagnostic(reports["shifted", "elf.so"]) == []
