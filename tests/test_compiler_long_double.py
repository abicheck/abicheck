"""Prove the long-double option bound against raw GCC artifacts and the client."""

from __future__ import annotations

import platform
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.compiler_long_double import (
    FORMATS,
    PROFILES,
    minimum_cover,
    selected_format,
)
from abiforge.run.compiler_long_double import replay


def test_long_double_selection_distinguishes_precision_and_storage_order():
    cover = minimum_cover()
    assert len(PROFILES) == len(set(PROFILES)) == len(cover) == 326
    assert len(set(cover.values())) == 4
    assert selected_format(()) == 80
    assert selected_format(("-mlong-double-64", "-m96bit-long-double")) is None
    assert (
        selected_format(
            ("-m96bit-long-double", "-mlong-double-64", "-m128bit-long-double")
        )
        == 64
    )
    assert selected_format(("-mlong-double-128", "-mlong-double-80")) == 80
    assert selected_format(("-mlong-double-80", "-mlong-double-128")) == 128
    assert FORMATS[80].size == FORMATS[128].size == 16
    assert FORMATS[80].mantissa != FORMATS[128].mantissa


@pytest.mark.abiforge_full
@pytest.mark.integration
def test_long_double_compact_schedule_reproduces_reference(tmp_path: Path):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        which(tool) for tool in ("g++", "nm", "objdump", "strip")
    ):
        pytest.skip("requires GCC and GNU binutils on Linux x86-64")
    full = replay(tmp_path / "full")
    compact = replay(tmp_path / "compact", compact=True)
    assert full["control"] == compact["control"]
    assert full["control"]["provider_contract"] == FORMATS[80].layout()
    assert full["control"]["matched_echo"] is True
    assert full["certificate"] == compact["certificate"]
    assert len(full["rows"]) == 326 and len(compact["rows"]) == 4
    for name, rep in full["certificate"]["profile_to_representative"].items():
        assert (
            full["rows"][name]["observation"] == compact["rows"][rep]["observation"]
        ), name
    rows = compact["rows"]
    widened = rows["mlong-double-128"]["observation"]["abi"]
    control = rows["default"]["observation"]["abi"]
    narrow = rows["mlong-double-64"]["observation"]["abi"]
    rejected = rows["m96bit-long-double"]["observation"]
    assert rejected["preprocess"]["exit"] == rejected["build_exit"] == 1
    assert "abi" not in rejected

    assert control["dwarf"] == widened["dwarf"]
    assert control["echo_moves"] != widened["echo_moves"]
    assert control["client"]["exit"] == 0
    assert widened["client"]["exit"] == narrow["client"]["exit"] == 2
    assert widened["client"]["matched_echo"] is None
    assert widened["client"]["provider_contract"] == FORMATS[128].layout()
    assert narrow["typed_checker"]["verdict"] == "BREAKING"
    assert any(
        finding["kind"] == "LONG_DOUBLE_ABI_CHANGED" and finding["symbol"] == "ld_echo"
        for finding in narrow["typed_checker"]["findings"]
    )
    assert all(
        row["stripped_checker"]["verdict"] == "NO_CHANGE"
        for row in (control, narrow, widened)
    )
