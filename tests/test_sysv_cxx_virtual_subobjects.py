# SPDX-License-Identifier: Apache-2.0
"""Check layout, construction phase, and stripped virtual-base slot evidence."""

from pathlib import Path
from shutil import which

import pytest

from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_virtual_subobjects import (
    compare_nested_slots,
    compare_slots,
    replay,
)


def _diagnostics(report):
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


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
@pytest.mark.parametrize(
    ("nested", "profiles", "observations"), [(False, 243, 4408), (True, 64, 4240)]
)
def test_sysv_cxx_virtual_subobjects_native(
    tmp_path: Path, compiler: str, nested: bool, profiles: int, observations: int
) -> None:
    if not native_glibc_version() or not which(compiler):
        pytest.skip(f"requires glibc SysV AMD64 and {compiler}")
    assert replay(tmp_path / "virtual", compiler, nested=nested) == {
        "profiles": profiles,
        "observations": observations,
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

    reports = result["reports"]
    breaking = reports["new", "libpilot.so"]
    assert breaking["verdict"] == "BREAKING"
    assert set(breaking["evidence_tiers"]) == {"elf"}
    anchored = _diagnostics(breaking)
    assert len(anchored) == 1 and anchored[0][:3] == ("Direct", "V0, V1", "V1, V0")
    assert _diagnostics(reports["new", "debug.so"]) == anchored
    assert _diagnostics(reports["control", "libpilot.so"]) == []
    assert _diagnostics(reports["shifted", "libpilot.so"]) == []


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["g++", "clang++"])
def test_sysv_cxx_nested_virtual_base_slot_reorder_at_l1(
    tmp_path: Path, compiler: str
) -> None:
    if not native_glibc_version() or not all(
        which(t) for t in (compiler, "clang++", "strip")
    ):
        pytest.skip(
            f"requires glibc SysV AMD64, {compiler}, the Clang header reader and strip"
        )
    result = compare_nested_slots(tmp_path / "nested-pair", compiler)
    old, new, control = (result["native"][case] for case in ("old", "new", "control"))
    assert old == control and old[:2] == new[:2] and old[4:] == new[4:] == (1, 71, 93)
    assert old[2:4] == new[2:4][::-1] and old[2] != old[3]

    reports = result["reports"]
    for route in ("l0", "l1_old", "l1_new"):
        assert reports[route]["verdict"] == "UNCONFIRMED" and not _diagnostics(
            reports[route]
        )
    l1 = reports["l1"]
    assert l1["verdict"] == "BREAKING" and "dwarf" in l1["evidence_tiers"]
    assert [row[:3] for row in _diagnostics(l1)] == [("P", "A, B", "B, A")]
    assert _diagnostics(reports["l2"]) == _diagnostics(l1)
    assert reports["l1_control"]["verdict"] == "NO_CHANGE"
