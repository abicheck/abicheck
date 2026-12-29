# SPDX-License-Identifier: Apache-2.0
"""Match Lean and frozen SysV clients for two kinds of tail padding reuse."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_tail_padding import PROFILES, RELEASED, SHAPE
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tail_padding import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tail_padding.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_tail_padding_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p != RELEASED).lower(),
            *map(str, SHAPE),
            str(p.base_offset),
            str(p.member_offset),
        ]
        for p in PROFILES
    ]


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"),
    (
        ("g++", "clang"),
        ("clang++", "clang"),
        pytest.param(
            "g++",
            "castxml",
            marks=pytest.mark.skipif(not which("castxml"), reason="requires CastXML"),
        ),
    ),
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_tail_padding_frozen_client(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler):
        pytest.skip(f"requires {compiler}")
    report = replay(tmp_path / "tail-padding", compiler=compiler, frontend=frontend)
    (tmp_path / f"layout-tail-padding-{compiler}-{frontend}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert report["frontend"] == frontend
    assert len(rows) == 4
    classes = set()
    for name, broken, size_text, align_text, base_text, member_text in _table():
        size, align, base, member = map(
            int, (size_text, align_text, base_text, member_text)
        )
        row = rows[name]
        assert row["trace"] == (
            size,
            align,
            1,
            size,
            align,
            base,
            size,
            align,
            1,
            size,
            align,
            member,
        )
        assert row["compatible"] == (broken == "false")
        assert not row["L0"]["diagnostics"]
        moved = tuple(
            sorted(
                change["symbol"]
                for change in row["L2"]["diagnostics"]
                if change["kind"] == "type_field_offset_changed"
            )
        )
        classes.add(moved)
        assert set(moved) == {
            tag
            for tag, offset in (("ViaBase", base), ("ViaMember", member))
            if offset != 1
        }
        if frontend == "clang":
            dsize = {
                (change["symbol"], change["old_value"], change["new_value"])
                for change in row["L2"]["diagnostics"]
                if change["kind"] == "tail_padding_reuse_changed"
            }
            assert {
                (tag, "16", "72")
                for tag, offset in (("ViaBase", base), ("ViaMember", member))
                if offset != 1
            } <= dsize
    assert len(classes) == 4
