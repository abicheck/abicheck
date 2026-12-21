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


@pytest.mark.parametrize("probe", ["0", "0 -5 0 7", "0 abc 0 7 0", "0 -5 0 7 0 1"])
def test_insert_requires_complete_observation(probe):
    row = assurance.model("E13")[0][0]
    assert row["op"] == "ins"
    with pytest.raises(ValueError, match="argument observation"):
        assurance.funcs.observed_call(row, probe)


@pytest.mark.parametrize("fragment", ["E10", "E16"])
def test_offset_replay_binds_profile_and_individual_reports(
    tmp_path, monkeypatch, fragment
):
    # Exercise one real Lean row per lane with a small, sealed test collection.
    assurance.model(fragment)
    monkeypatch.setitem(assurance.SIZES, fragment, 1)
    raw = tmp_path / "raw"
    raw.mkdir()
    save = assurance.offsets.save
    save(raw / "profile.json", dict(cc="gcc", version="14", target="x86_64-linux-gnu"))
    layout = [[0, 1], 2, 1] if fragment == "E10" else [[0], 2, 2]
    save(raw / "layout.json", {"old": {"0": [[0], 1, 1]}, "new": {"0": layout}})
    change = dict(symbol="s0", severity="breaking", field_name="f0")
    if fragment == "E10":
        changes = [
            dict(change, kind="type_size_changed", field_name=None),
            dict(
                change,
                kind="type_field_added_compatible",
                field_name="ins",
                severity="compatible",
            ),
            dict(
                change,
                kind="type_field_offset_changed",
                old_value="0",
                new_value="8",
                compatibility_decision="BREAKING",
                contract_relevance="IN_CONTRACT",
            ),
        ]
        save(raw / "compare_gcc.json", dict(changes=changes))
    else:
        changes = [
            dict(
                change,
                kind="type_field_type_changed",
                old_value="char",
                new_value="short",
            ),
            dict(
                change,
                kind="type_size_changed",
                field_name=None,
                old_value="8",
                new_value="16",
            ),
            dict(
                change,
                kind="type_alignment_changed",
                field_name=None,
                old_value="8",
                new_value="16",
            ),
        ]
        for lane in ("both", "hdr", "dwarf"):
            save(
                raw / f"compare_gcc_{lane}.json",
                dict(changes=changes[:2] if lane == "dwarf" else changes),
            )
    manifest = dict(
        schema=1,
        fragment=fragment,
        compiler="gcc",
        limit=None,
        files=assurance.provenance.inventory(raw),
        tools={"gcc": "fixture"},
        packages={"abicheck": "fixture"},
        source_sha256="fixture",
        commands=[["gcc", "-shared"]],
    )
    (raw / "collection.json").write_bytes(certificates.encode(manifest))
    items = list(assurance._offset_records(raw, fragment, "gcc"))
    out = tmp_path / "good"
    certificates.store(out, reversed(items))
    assert assurance.replay_campaign(
        out, out / "index.json", fragment, "gcc", collection=raw
    ) == len(items)
    items[0]["evidence"]["report"][0]["description"] = "different"
    bad = tmp_path / "bad"
    certificates.store(bad, items)
    with pytest.raises(ValueError, match="differs from collection"):
        assurance.replay_campaign(
            bad, bad / "index.json", fragment, "gcc", collection=raw
        )
