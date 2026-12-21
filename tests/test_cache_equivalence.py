# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import platform
import shutil

import pytest

from abiforge.run.cache_equivalence import check, run


@pytest.mark.parametrize(
    "lane", ["cold", "warm", "incremental", "first", "second", "after_parallel"]
)
@pytest.mark.parametrize("axis", ["identity", "fields", "functions", "profile"])
def test_stale_extraction(lane, axis):
    old = dict(fields=[("value", 32)], identity="R", functions=["f"], profile="v1")
    new = {**old, "fields": [("value", 64)]}
    states = dict(
        reference=old,
        cold=old,
        warm=old,
        clean=new,
        incremental=new,
        first=new,
        second=new,
        after_parallel=new,
    )
    check(states)
    states[lane] = {**states[lane], axis: None}
    with pytest.raises(ValueError, match=lane):
        check(states)


@pytest.mark.integration
@pytest.mark.slow
@pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() != "x86_64"
    or not shutil.which("castxml")
    or not shutil.which("g++"),
    reason="Linux C++ headers",
)
def test_warm_incremental_parallel_and_reference(tmp_path):
    result = run(tmp_path / "cache-test")
    assert result["incremental"] == result["clean"] != result["cold"]
