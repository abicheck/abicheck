# SPDX-License-Identifier: Apache-2.0
"""C++17 payload growth, padding boundaries and static storage controls."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abiforge.model.finding import Finding
from abiforge.run.calibration_cxx import template_variant
from abiforge.run.linux_calibration import _build


@pytest.mark.parametrize(("width", "count"), [(0, 2), (12, 5), (1, 3), (True, 2)])
def test_reject_inputs_outside_the_checked_template_domain(
    width: int, count: int
) -> None:
    with pytest.raises(ValueError):
        template_variant(width, count)


def test_template_contract_protects_both_outer_findings_and_static_storage() -> None:
    changes = (
        Finding(
            "TYPE_FIELD_OFFSET_CHANGED", "Packet", field_name="tail", impact="BREAKING"
        ),
        Finding("TYPE_SIZE_CHANGED", "Packet", impact="BREAKING"),
    )
    required = template_variant(5, 2).claims
    assert all(c.violation(changes, {}) is None for c in required)
    for row in changes:
        assert any(c.violation((row,), {}) for c in required)
    control = template_variant(5, 2, static=True).claims
    for name in ("Packet", "Box", "Box<int>"):
        false_block = (Finding("TYPE_SIZE_CHANGED", name, impact="BREAKING"),)
        assert any(c.violation(false_block, {}) for c in control)


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not shutil.which("g++")
    or not shutil.which("readelf"),
    reason="requires Linux x86-64 G++ and binutils",
)
@pytest.mark.parametrize(
    ("width", "count", "static", "after"),
    [
        (4, 2, False, "8 16"),
        (5, 2, False, "12 24"),
        (9, 5, False, "16 80"),
        (9, 5, True, "4 20"),
    ],
)
def test_box_stride_and_tail_offset(
    tmp_path: Path, width: int, count: int, static: bool, after: str
) -> None:
    pair = template_variant(width, count, static=static)
    old, new = tmp_path / "old", tmp_path / "new"
    _build(old, pair.old)
    _build(new, pair.new)
    assert pair.witness(old, new).endswith(f" -> {after}")

    # A different concrete width in the same stride class must fail the probe.
    other = template_variant(3 if width == 4 else width + 1, count, static=static)
    with pytest.raises(subprocess.CalledProcessError):
        other.witness(old, new)
