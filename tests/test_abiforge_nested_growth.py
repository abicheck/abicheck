# SPDX-License-Identifier: Apache-2.0
"""Nested C17 array witnesses across two padding thresholds."""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abiforge.run.calibration_nested import nested_variant


@pytest.mark.parametrize(("width", "count"), [(0, 2), (12, 2), (1, 1), (1, 3)])
def test_outside_nested_domain(width: int, count: int) -> None:
    with pytest.raises(ValueError):
        nested_variant(width, count)


@pytest.mark.parametrize("count", [2, 5])
def test_nested_claims_preserve_both_entities(count: int) -> None:
    pairs = [nested_variant(width, count) for width in range(1, 12)]
    assert len({p.old for p in pairs}) == 1
    assert len({p.new for p in pairs}) == 11
    for width, pair in enumerate(pairs, 1):
        assert f"slots[{count - 1}].value" in pair.new.implementation
        assert f"char aux[{width}];" in pair.new.header
        assert {c.entity.label: c.required for c in pair.claims} == {
            "Leaf": width > 3,
            "Packet": width > 3,
        }


@pytest.mark.integration
@pytest.mark.skipif(
    (platform.system(), platform.machine()) != ("Linux", "x86_64")
    or not shutil.which("gcc"),
    reason="requires Linux x86-64 GCC",
)
@pytest.mark.parametrize(
    ("width", "count", "address"), [(3, 2, 16), (4, 2, 24), (7, 5, 60), (8, 5, 80)]
)
def test_last_address_and_wrong_member_width(
    tmp_path: Path, width: int, count: int, address: int
) -> None:
    pair = nested_variant(width, count)
    old, new = tmp_path / "old", tmp_path / "new"
    for directory, source in ((old, pair.old), (new, pair.new)):
        directory.mkdir()
        (directory / "api.h").write_text(source.header, encoding="utf-8")
    assert pair.witness(old, new).endswith(f" -> {address}")

    # The same last address alone does not certify which header we built.
    sibling = nested_variant({3: 1, 4: 5, 7: 6, 8: 11}[width], count)
    (new / "api.h").write_text(sibling.new.header, encoding="utf-8")
    with pytest.raises(subprocess.CalledProcessError):
        pair.witness(old, new)
