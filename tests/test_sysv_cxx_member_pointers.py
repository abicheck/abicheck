# SPDX-License-Identifier: Apache-2.0
"""Audit Itanium member-pointer returns against the exported Lean schedules."""

from __future__ import annotations

import csv
import json
from itertools import product
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_member_pointers import RELEASED, SELECTIONS, Layout
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_member_pointers import replay_declared, replay_hidden


def _table(name: str) -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures" / f"{name}.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_member_pointer_schedules_match_lean() -> None:
    values = _table("sysv_cxx_member_pointers")
    assert len(values) == 81
    assert values == [
        [
            f"{old.name}:{new.name}",
            str(old == new).lower(),
            *(
                str(v)
                for pair in zip(old.results, new.results, strict=True)
                for v in pair
            ),
        ]
        for old, new in product(SELECTIONS, repeat=2)
    ]
    assert sum(label == "true" for _, label, *_ in values) == 9
    assert _table("sysv_cxx_member_pointer_layouts") == [
        [
            f"{old}-to-{new}",
            str(old != new).lower(),
            str(RELEASED.encoding(old)[0]),
            str(RELEASED.encoding(new)[0]),
            str(old.right_offset),
            str(new.right_offset),
        ]
        for old, new in product(Layout, repeat=2)
    ]


_requires_sysv = pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)


@pytest.mark.integration
@_requires_sysv
def test_l2_and_frozen_member_pointer_base_adjustment(tmp_path: Path) -> None:
    rows = replay_declared(tmp_path / "declared")
    (tmp_path / "declared-member-adjustment-summary.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
    for name, changed, old_data, new_data, old_this, new_this in _table(
        "sysv_cxx_member_pointer_layouts"
    ):
        row = rows[name]
        assert row["l0"] == "UNCONFIRMED"
        assert row["l2"] == ("BREAKING" if changed == "true" else "NO_CHANGE")
        assert row["old_data_offset"] == int(old_data)
        assert row["data_offset"] == int(new_data)
        assert row["old_encoding"] == (int(old_data), 2, int(old_this), 1)
        assert row["encoding"] == (int(new_data), 2, int(new_this), 1)


@pytest.mark.integration
@_requires_sysv
def test_frozen_cxx_hidden_member_pointer_values(tmp_path: Path) -> None:
    report = replay_hidden(tmp_path / "hidden")
    (tmp_path / "hidden-member-values-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    assert report["native_pairs"] == {
        name: label == "true" for name, label, *_ in _table("sysv_cxx_member_pointers")
    }
    rows = report["rows"]
    assert rows["null-null"]["encoding"] == (-1, 0, 0, 0)
    assert rows["left-direct"]["encoding"] == (8, 1, 16, 0)
    assert rows["left-direct"]["results"] == (11, 329)
    assert rows["right-virtual"]["encoding"] == (24, 2, 16, 1)
    assert rows["right-virtual"]["results"] == (29, 229)
    assert all(row["l0"] == "UNCONFIRMED" for row in rows.values())
    assert all(row["l2"] == row["l4_l5"] == "NO_CHANGE" for row in rows.values())
