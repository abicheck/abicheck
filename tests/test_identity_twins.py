# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import platform
import shutil

import pytest

from abiforge.run.identity_twins import check, owners, run


@pytest.mark.parametrize("seed", range(10))
def test_leaf_identity_would_conflate_distinct_changes(seed):
    names = owners(seed)
    assert names == owners(seed)
    before = dict.fromkeys(names, 32)
    for owner in names:
        after = {**before, owner: 64}
        finding = dict(
            kind="type_field_offset_changed",
            symbol=owner,
            field_name="value",
            old_value="32",
            new_value="64",
        )
        assert check(before, after, [finding])
        assert not check(before, after, [finding, finding])
        for other in ["Record", *names]:
            if other != owner:
                assert not check(before, after, [{**finding, "symbol": other}])


@pytest.mark.integration
@pytest.mark.skipif(
    platform.system() != "Linux"
    or platform.machine() != "x86_64"
    or not shutil.which("castxml")
    or not shutil.which("g++"),
    reason="Linux C++ headers",
)
def test_native_homonyms(tmp_path):
    cases = run(tmp_path, "g++", 0)
    assert len(cases) == 5
    assert all(row["agree"] for row in cases), cases


def test_subset_replay_rejects_foreign_declarations(tmp_path):
    import json

    from abiforge.run.identity_twins import replay

    target = owners(0)[0]
    for names in [[target, target], ["foreign"]]:
        (tmp_path / "axes.json").write_text(json.dumps(dict(declarations=names)))
        with pytest.raises(ValueError, match="invalid fixture"):
            replay(tmp_path, target, "g++")
    (tmp_path / "axes.json").write_text(json.dumps(dict(declarations=[])))
    assert replay(tmp_path, target, "g++") is None
