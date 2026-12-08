"""Validate external TLS initialization through flags on both build sides."""

from __future__ import annotations

import platform
from collections import Counter
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_tls_init import INIT, NO_INIT, Profile, minimum_cover
from abiforge.run.compiler_tls_init import replay


def test_external_tls_init_model_preserves_final_client_switch():
    cover = minimum_cover()
    assert len(cover) == 50
    assert len(set(cover.values())) == 4
    assert Profile(True, (NO_INIT,), (NO_INIT, INIT)).client_uses_hook
    assert not Profile(True, (INIT,), (INIT, NO_INIT)).client_uses_hook


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_external_tls_init_full_reference_matches_a_frozen_client_schedule(
    tmp_path: Path,
):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact schedule", compact=True)
    assert full["certificate"] == compact["certificate"]
    assert len(full["rows"]) == 50 and len(compact["rows"]) == 4
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name

    observations = [row["observation"] for row in full["rows"].values()]
    assert Counter(row["client"]["replacement_exit"] for row in observations) == {
        83: 40,
        2: 10,
    }
    dynamic = full["rows"]["dynamic--default--default"]["observation"]
    constant = full["rows"]["constant--default--default"]["observation"]
    assert dynamic["provider"]["tls_section"] == ".tbss"
    assert dynamic["provider"]["checker"]["constant"]["findings"] == [
        ("FUNC_ADDED", "_ZTH7cpp_tls")
    ]
    assert dynamic["client"]["weak_initializer_import"]
    assert constant["provider"]["tls_section"] == ".tdata"
    assert ("FUNC_REMOVED_ELF_ONLY", "_ZTH7cpp_tls") in constant["provider"]["checker"][
        "dynamic"
    ]["findings"]
    assert constant["provider"]["checker"]["dynamic"]["verdict"] == "BREAKING"
    assert constant["client"]["weak_initializer_import"]
    assert dynamic["client"]["sha256"] == constant["client"]["sha256"]
    assert constant["client"]["replacement_exit"] == 83
