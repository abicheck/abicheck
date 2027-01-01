# SPDX-License-Identifier: Apache-2.0
"""Audit Itanium member-pointer returns against the exported Lean schedules."""

from __future__ import annotations

import csv
import json
import subprocess
from itertools import product
from pathlib import Path
from shutil import which

import pytest

from abicheck.buildsource.source_abi import SourceAbiSurface, SourceAbiTu
from abicheck.buildsource.source_extractors.clang_member_pointer import (
    collect_member_pointer_targets,
)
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
    assert all(row["l2"] == "NO_CHANGE" for row in rows.values())
    assert rows["right-virtual"]["l4_l5"] == "NO_CHANGE"
    assert rows["left-direct"]["findings"] == [
        (
            "source_member_pointer_target_changed",
            "choose_data",
            "data member Right::data via Right",
            "data member Left::data via Left",
        ),
        (
            "source_member_pointer_target_changed",
            "choose_method",
            "virtual function Right::eval (_ZNK5Right4evalEv) via Right",
            "member function Right::read (_ZNK5Right4readEv) via Right",
        ),
    ]


@pytest.mark.integration
@pytest.mark.skipif(not which("clang++"), reason="requires Clang AST JSON")
def test_member_pointer_selector_does_not_escape() -> None:
    source = r"""
struct Owner { int x; int y; };
using Pointer = int Owner::*;
static volatile unsigned local_selector = 1;
static volatile unsigned exposed_selector = 1;

extern "C" Pointer local() {
    const unsigned selected = local_selector;
    if (selected == 1) return &Owner::x;
    return nullptr;
}
extern "C" Pointer exposed() {
    const unsigned selected = exposed_selector;
    if (selected == 1) return &Owner::y;
    return nullptr;
}
extern "C" volatile unsigned* change_selector() { return &exposed_selector; }
"""
    ast = subprocess.run(
        [
            "clang++",
            "--target=x86_64-linux-gnu",
            "-std=c++17",
            "-x",
            "c++",
            "-fsyntax-only",
            "-Xclang",
            "-ast-dump=json",
            "-",
        ],
        input=source,
        text=True,
        capture_output=True,
        check=True,
        timeout=30,
    )
    observations = collect_member_pointer_targets(json.loads(ast.stdout))
    assert observations == {"local": {"": "data member Owner::x"}}
    tu = SourceAbiTu(member_pointer_targets=observations)
    surface = SourceAbiSurface(member_pointer_targets=observations)
    assert SourceAbiTu.from_dict(tu.to_dict()).member_pointer_targets == observations
    assert (
        SourceAbiSurface.from_dict(surface.to_dict()).member_pointer_targets
        == observations
    )
