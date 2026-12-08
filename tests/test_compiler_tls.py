"""Validate joint TLS observations across the complete bounded GCC grid."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_tls import Profile, minimum_cover
from abiforge.run.compiler_tls import replay


def test_tls_model_accounts_for_local_exec_and_the_gnu2_segment_switch():
    cover = minimum_cover()
    assert len(cover) == 425
    assert len(set(cover.values())) == 10
    direct = Profile(("initial-exec", "local-dynamic"), ("gnu", "gnu2"), ())
    indirect = Profile(direct.models, direct.dialects, ("-mno-tls-direct-seg-refs",))
    assert direct.builds_shared_library and direct.loads_large_tls_late
    assert direct.relocation_types(late=False) == (
        "DTPOFF32",
        "GOTPC32_TLSDESC",
        "TLSDESC_CALL",
    )
    assert direct.relocation_types(late=True) == ("GOTPC32_TLSDESC", "TLSDESC_CALL")
    assert direct.late_segment_access == "indexed"
    assert indirect.late_segment_access == "thread-pointer"
    assert not Profile(("local-exec",), (), ()).builds_shared_library


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_tls_full_reference_matches_an_independent_minimum_schedule(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "objdump")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact schedule", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert (
        full["controls"] == compact["controls"] == {"startup": 61, "late": {"exit": 17}}
    )
    assert len(full["rows"]) == 425 and len(compact["rows"]) == 10
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name

    observations = [row["observation"] for row in full["rows"].values()]
    assert {row["direct_executable"]["client_exit"] for row in observations} == {61}
    assert Counter(row["startup"]["exit"] for row in observations) == {0: 325, 1: 100}
    assert Counter(
        row["late"]["client"]["exit"]
        for row in observations
        if row["late"]["exit"] == 0
    ) == {
        17: 225,
        2: 100,
    }
    initial = full["rows"]["initial-exec--default--default"]["observation"]
    assert initial["startup"]["client_exit"] == 61
    assert (
        initial["late"]["client"]["error"]
        == "cannot allocate memory in static TLS block"
    )
    assert ("STATIC_TLS_INTRODUCED", "DF_STATIC_TLS") in initial["late"]["checker"][
        "findings"
    ]
    assert initial["late"]["checker"]["verdict"] == "COMPATIBLE_WITH_RISK"
