"""Verify the bounded GCC 14.2 ABI value inventory and alias precedence."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.gcc_abi_version_values import PROFILES, VersionProfile, byte_cover
from abiforge.run.gcc_abi_version_values import replay
from abiforge.run.single_factors import run

_OLD = "_Z5probeU8__vectori"
_NEW = "_Z5probeDv4_i"


def test_version_values_close_the_published_primary_and_compatibility_domain():
    cover = byte_cover()
    assert tuple(cover) == PROFILES
    assert len({p.flags() for p in cover}) == 1260
    assert {p.primary for p in cover} == {None, 0, *range(2, 20)}
    assert {p.compatibility for p in cover} == {None, *range(20)}
    assert Counter(p.symbol_key() for p in cover) == {
        (_OLD, (_OLD,)): 20,
        (_OLD, (_NEW, _OLD)): 106,
        (_NEW, (_NEW,)): 954,
        (_NEW, (_NEW, _OLD)): 180,
    }
    assert all(
        profile.symbol_key() == representative.symbol_key()
        for profile, representative in cover.items()
    )


def test_warning_version_supplies_compatibility_only_when_omitted():
    assert VersionProfile(None, None, 2).symbol_key() == (_NEW, (_NEW, _OLD))
    assert VersionProfile(None, 0, 2).symbol_key() == (_NEW, (_NEW,))
    assert VersionProfile(2, None, 2).symbol_key() == (_OLD, (_OLD,))
    assert VersionProfile(2, 0, 2).symbol_key() == (_OLD, (_NEW, _OLD))
    assert VersionProfile(None, 1, 4).symbol_key() == (_NEW, (_NEW, _OLD))


@pytest.mark.integration
def test_gcc_14_rebuilds_four_distinct_elf_classes(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "nm"
    ):
        pytest.skip("requires GNU nm on Linux x86-64")
    for candidate in ("g++-14", "g++"):
        cc = which(candidate)
        if cc and run([cc, "-dumpfullversion"], None).stdout.strip() == "14.2.0":
            break
    else:
        pytest.skip("requires GCC 14.2.0")
    report = replay(tmp_path, cc, compact=True)
    assert report["rejected_primary_value"] == 1
    assert len(report["rows"]) == 4
    assert len({row["provider_sha256"] for row in report["rows"].values()}) == 4
    assert {
        tuple(s for s in row["exports"] if s != "release_id")
        for row in report["measurements"].values()
    } == {
        (_OLD,),
        (_NEW,),
        (_NEW, _OLD),
    }
    for name, row in report["measurements"].items():
        assert row["clients"][_OLD]["execution"]["exit"] == (
            0 if _OLD in row["exports"] else 127
        ), name
        assert row["clients"][_NEW]["execution"]["exit"] == (
            0 if _NEW in row["exports"] else 127
        ), name
