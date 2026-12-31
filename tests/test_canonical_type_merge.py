# SPDX-License-Identifier: Apache-2.0
"""Canonical rows of several translation units, and a layout pass that stopped."""

from __future__ import annotations

import shutil
from itertools import permutations
from pathlib import Path

import pytest

from abicheck.extract.headers.clang.layout_probe import run_builtin_layout_dump
from abicheck.model.source_name_table import CANONICAL_TYPE, merged_canonical_types

_SLOT = f"{CANONICAL_TYPE}result f"


@pytest.mark.parametrize("stated", [("A", "B", "A"), ("A", "A", "B")])
def test_a_row_that_two_units_dispute_is_known_to_none(stated: tuple[str, ...]) -> None:
    for order in permutations(stated):
        tables = [{_SLOT: value, "other row": value} for value in order]
        merged = merged_canonical_types(tables)
        assert all(table is not None and _SLOT not in table for table in merged)
        # Every other family keeps its own rule for a disagreement.
        assert [table and table["other row"] for table in merged] == list(order)


def test_an_agreed_row_and_a_missing_table_stay() -> None:
    tables = [{_SLOT: "A"}, None, {}, {_SLOT: "A"}]
    assert merged_canonical_types(iter(tables)) == tables


@pytest.mark.integration
@pytest.mark.parametrize("found", [True, False])
def test_a_layout_run_that_stopped_gives_no_layout(tmp_path: Path, found: bool) -> None:
    """Clang still lays ``S`` out after the missing include, without ``slot``."""
    if (clang := shutil.which("clang++")) is None:
        pytest.skip("clang++ is not installed")
    include = tmp_path / "include"
    include.mkdir()
    (include / "dep.h").write_text("struct Dep { long long v[4]; };\n")
    header = tmp_path / "api.h"
    header.write_text("#include <dep.h>\nstruct S { char lead; Dep slot; };\n")
    records = run_builtin_layout_dump(
        clang,
        "gnu",
        [header],
        [include] if found else [],
        ["S"],
        sysroot=None,
        nostdinc=False,
        gcc_options=None,
        gcc_option_tokens=(),
        force_cpp=True,
        force_cpp20=False,
        system_includes=(),
    )
    if not found:
        assert records is None
        return
    (size,) = (r["size_bits"] for r in records or () if r["qualified_name"] == "S")
    assert size == 320
