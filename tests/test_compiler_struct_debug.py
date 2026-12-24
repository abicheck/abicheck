"""Validate ordered aggregate debug policies against their complete reference."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_struct_debug import PROFILES, FileScope, minimum_cover
from abiforge.run.compiler_struct_debug import replay


def test_struct_debug_model_validates_each_option_after_its_clauses():
    profiles = {profile.name: profile for profile in PROFILES}
    assert len(profiles) == len({profile.directory for profile in PROFILES}) == 949
    assert len(set(minimum_cover().values())) == 17
    combined = profiles["detailed=dir:ord:base,none"]
    two_flags = profiles["detailed=dir:ord:base--detailed=none"]
    reversed_flags = profiles["detailed=none--detailed=dir:ord:base"]
    assert combined.policy.accepted and combined.policy.direct == (
        FileScope.NONE,
        FileScope.NONE,
    )
    assert not two_flags.policy.accepted
    assert reversed_flags.policy.accepted and reversed_flags.policy.direct == (
        FileScope.BASE,
        FileScope.NONE,
    )
    assert profiles["reduced"].policy.direct == (FileScope.SYS, FileScope.ANY)
    assert profiles["reduced"].policy.indirect == (FileScope.BASE, FileScope.BASE)


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_rebuild_struct_debug_schedule_against_complete_domain(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "readelf")
    ):
        pytest.skip("requires native Linux x86-64 GCC and GNU binutils")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact schedule", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert full["controls"] == compact["controls"]
    assert [len(report["rows"]) for report in (full, compact)] == [949, 17]
    stats: Counter[str] = Counter()
    for name, row in full["rows"].items():
        rep = full["certificate"]["profile_to_representative"][name]
        observed = row["observation"]
        assert observed == compact["rows"][rep]["observation"], name
        if observed["original"]["compiler"]["exit"]:
            stats["rejected"] += 1
            assert "client" not in observed
            assert observed["original"] == observed["swapped"]
        else:
            stats[observed["checker"]["verdict"]] += 1
            assert observed["client"] == {"original": 27, "swapped": 72}
    assert stats == {"rejected": 149, "BREAKING": 678, "NO_CHANGE": 122}
    reduced = full["rows"]["reduced"]["observation"]["swapped"]["linked"]["types"]
    assert reduced["SystemOrdinaryIndirect"]["fields"] == {"left": 4, "right": 0}
    assert reduced["RemoteOrdinaryIndirect"]["declaration"]
    assert reduced["RemoteGenericIndirect<int>"]["fields"] == {"left": 4, "right": 0}
    assert reduced["RemoteGenericDefinition<int>"]["fields"] == {"left": 0, "right": 4}
    public = full["controls"]["public_comparisons"]
    assert public["forward_declarations"] == {
        "exit": 0,
        "verdict": "NO_CHANGE",
        "assurance": "partial",
        "changes": [],
    }
    assert public["full"]["exit"] == public["baseonly"]["exit"] == 4
    full_fields = [
        name
        for kind, name in public["full"]["changes"]
        if kind == "type_field_offset_changed"
    ]
    base_fields = [
        name
        for kind, name in public["baseonly"]["changes"]
        if kind == "type_field_offset_changed"
    ]
    assert full_fields.count("RemoteOrdinaryDirect") == 2
    assert "RemoteOrdinaryDirect" not in base_fields
    assert len(full_fields) == 24 and len(base_fields) == 8
