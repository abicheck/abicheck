# SPDX-License-Identifier: Apache-2.0
import copy

import pytest

from formal.experiments import assurance, certificates


def sample():
    profile = dict(
        compiler="gcc",
        target="x86_64-linux-gnu",
        version="14",
        artifacts_sha256="a" * 64,
    )
    return [
        assurance.issue("E14b", i, "both", profile, [True, ["0"]], "broken")
        for i in range(2)
    ]


def test_reindexed_subset_and_wrong_compiler(tmp_path):
    out = tmp_path / "cases"
    certificates.store(out, sample())
    idx = out / "index.json"
    assert assurance.replay_campaign(out, idx, "E14b", "gcc", 2) == 2
    with pytest.raises(ValueError, match="missing 1188"):
        assurance.replay_campaign(out, idx, "E14b", "gcc")
    with pytest.raises(ValueError, match="unexpected case"):
        assurance.replay_campaign(out, idx, "E14b", "gcc", 1)
    with pytest.raises(ValueError, match="wrong compiler"):
        assurance.replay_campaign(out, idx, "E14b", "clang", 2)
    with pytest.raises(ValueError, match="invalid sample"):
        assurance.replay_campaign(out, idx, "E16", "gcc", 2)


def test_mixed_runs(tmp_path):
    one, two = sample()
    two = copy.deepcopy(two)
    two["profile"]["artifacts_sha256"] = "b" * 64
    out = tmp_path / "cases"
    certificates.store(out, [one, two])
    with pytest.raises(ValueError, match="mixed profiles"):
        assurance.replay_campaign(out, out / "index.json", "E14b", "gcc", 2)
