"""A replayed public alias and its header finding agree on the changed name."""

import shutil
import sys

import pytest

from abicheck.buildsource.source_diff import diff_source_abi
from abicheck.checker import compare
from abiforge.model.seeds import SEED_BY_NAME
from abiforge.operators import OP_BY_NAME
from abiforge.run.harness import _as_config, build, build_new


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="ELF source-replay cell")
def test_retargeted_alias_is_reported_once_across_evidence_layers(tmp_path):
    if not all(shutil.which(driver) for driver in ("gcc", "clang")):
        pytest.skip("requires GCC for the provider and Clang for source replay")
    seed = SEED_BY_NAME["c_core"]
    config = _as_config(seed, "gcc").with_(
        header_backend="clang", sources=True, build_data=True
    )
    old = build(seed, config, tmp_path / "old").snapshot
    new = build_new(
        OP_BY_NAME["typedef_retarget"], seed, config, tmp_path / "new"
    ).snapshot
    replay = diff_source_abi(old.build_source.source_abi, new.build_source.source_abi)
    assert [(c.kind.name, c.symbol) for c in replay if c.symbol == "handle_t"] == [
        ("PUBLIC_TYPEDEF_TARGET_CHANGED", "handle_t")
    ]
    changes = compare(old, new).changes
    assert [c.kind.name for c in changes if c.symbol == "handle_t"] == [
        "TYPEDEF_BASE_CHANGED"
    ]
