# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import platform
import shutil

import pytest

from formal.experiments import edit_pairs as pairs


def test_order_masking_and_cancellation():
    table = pairs.reference()
    assert len(table) == 20
    assert "insert+insert" not in table
    assert table["swap+insert"] != table["insert+swap"]
    assert table["insert"] == table["base"]
    assert table["insert+pack"] != table["pack"]
    for edit in ("pack", "widen", "swap"):
        assert table[edit] != table["base"]
        assert table[f"{edit}+{edit}"] == table["base"]


def test_insert_twice_is_outside_domain():
    op = pairs.operator("insert")
    with pytest.raises(ValueError, match="duplicate insertion"):
        op.edit(op.edit(pairs.SEED.roles))


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() != "x86_64"
    or not all(shutil.which(c) for c in ("gcc", "castxml", "abicheck")),
    reason="requires Linux toolchain",
)
def test_ordered_pairs_against_native_client(tmp_path):
    cases = {c["name"]: c for c in pairs.run(tmp_path / "ordered", "gcc")}
    assert cases["base"]["reads"] == cases["pack+pack"]["reads"] == "17 34"
    assert cases["swap"]["reads"] != "17 34"
    assert cases["swap+swap"]["check"]["status"] == "no_offset_change"
    assert cases["swap"]["check"]["status"] == "verified"
