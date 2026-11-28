"""A stored baseline with legacy vtable evidence uses the method-level fallback."""

import shutil
import sys

import pytest

from abicheck.checker import compare
from abicheck.serialization import snapshot_from_dict, snapshot_to_dict
from abiforge.model.seeds import SEED_BY_NAME
from abiforge.operators import OP_BY_NAME
from abiforge.run.harness import _as_config, build, build_new


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF C++ virtual dispatch")
def test_new_virtual_against_baseline_with_unreliable_slot_order(tmp_path):
    if not all(shutil.which(driver) for driver in ("g++", "clang++")):
        pytest.skip("requires G++ and Clang")
    seed = SEED_BY_NAME["cxx_classes"]
    config = _as_config(seed, "gcc").with_(header_backend="clang")
    old = build(seed, config, tmp_path / "old").snapshot
    new = build_new(
        OP_BY_NAME["virtual_method_add"], seed, config, tmp_path / "new"
    ).snapshot
    live = compare(old, new)
    assert any(
        c.kind.name == "TYPE_VTABLE_CHANGED" and c.symbol == "Shape"
        for c in live.changes
    )
    # The flat snapshot format preserves this marker when an older Clang
    # baseline is saved again. Keep the compiled declarations and ELF facts.
    baseline = snapshot_to_dict(old)
    baseline["clang_vtable_facts_reliable"] = False
    with pytest.warns(UserWarning, match="clang_vtable_facts_reliable"):
        restored = snapshot_from_dict(baseline)
    stored = compare(restored, new)
    methods = [
        c.symbol for c in stored.changes if c.kind.name == "VIRTUAL_METHOD_ADDED"
    ]
    assert methods == ["_ZNK5Shape9perimeterEv"]
