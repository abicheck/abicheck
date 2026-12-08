"""Prove the joint header and linker sysroot certificate against GCC."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_sysroot_options import (
    DRIVER_FLAG,
    DRIVER_ROOT,
    EXPLICIT_DIR,
    EXPLICIT_EQUALS,
    EXPLICIT_VARIABLE,
    HEADER_FLAG,
    HEADER_ROOT,
    HOST_ROOT,
    NO_STANDARD,
    PROFILES,
    HeaderSearch,
    header_search,
    linker_root,
    minimum_cover,
    profile_name,
)
from abiforge.run.compiler_sysroot_options import replay


def test_header_and_linker_roots_remain_independent_in_the_cover():
    cover = minimum_cover()
    assert len(PROFILES) == len(set(PROFILES)) == len(cover) == 326
    assert len(set(cover.values())) == 12
    p = (HEADER_FLAG, DRIVER_FLAG, EXPLICIT_VARIABLE)
    assert header_search(p, explicit_present=True) == HeaderSearch(
        f"{HEADER_ROOT}/{EXPLICIT_DIR}"
    )
    assert header_search(p, explicit_present=False) == HeaderSearch(
        f"{HEADER_ROOT}/usr/include"
    )
    assert linker_root(p) == DRIVER_ROOT
    assert linker_root((HEADER_FLAG,)) == HOST_ROOT
    assert header_search(
        (HEADER_FLAG, NO_STANDARD, EXPLICIT_EQUALS), explicit_present=False
    ) == HeaderSearch(None, "missing-header")
    assert header_search(
        (HEADER_FLAG, NO_STANDARD), explicit_present=False
    ) == HeaderSearch(None, "no-search-path")


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_sysroot_compact_replays_all_header_and_linker_results(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not which(
        "g++"
    ):
        pytest.skip("requires GCC on Linux x86-64")
    full, compact = (
        replay(tmp_path / "full"),
        replay(tmp_path / "compact", compact=True),
    )
    assert full["certificate"] == compact["certificate"]
    assert full["control_client_value"] == compact["control_client_value"] == 17
    rows = full["rows"]
    assert len(rows) == 326 and len(compact["rows"]) == 12
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert rows[name]["observation"] == compact["rows"][rep]["observation"], name

    direct, reverse = (
        rows[profile_name(p)]["observation"]
        for p in [
            (HEADER_FLAG, DRIVER_FLAG, EXPLICIT_VARIABLE),
            (EXPLICIT_EQUALS, DRIVER_FLAG, HEADER_FLAG),
        ]
    )
    assert direct == reverse
    assert direct["headers"]["explicit-present"]["header"].startswith(
        f"{HEADER_ROOT}/{EXPLICIT_DIR}/"
    )
    assert direct["headers"]["explicit-present"]["abi"]["client_value"] == 44
    assert direct["headers"]["explicit-missing"]["abi"]["client_value"] == 43
    assert direct["linker"]["archive"].startswith(f"{DRIVER_ROOT}/")
    assert direct["linker"]["abi"]["client_value"] == 51
    assert direct["linker"]["abi"]["checker_findings"] == [
        ("FUNC_ADDED", "root_link_tag", "COMPATIBLE")
    ]
    only_headers = rows[profile_name((HEADER_FLAG,))]["observation"]
    assert only_headers["linker"]["archive"].startswith(f"{HOST_ROOT}/")
    disabled = rows[profile_name((HEADER_FLAG, EXPLICIT_EQUALS, NO_STANDARD))][
        "observation"
    ]
    assert disabled["headers"]["explicit-missing"]["diagnostic"] == "missing-header"
    assert "abi" not in disabled["headers"]["explicit-missing"]
    assert disabled["headers"]["explicit-present"]["abi"]["client_value"] == 44
