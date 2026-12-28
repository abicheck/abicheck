# SPDX-License-Identifier: Apache-2.0
"""Check the x87 alignment and result certificate against native callees."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_call_allocation import State
from abiforge.model.sysv_x87_transport import EXPORT, Shape, certified_fixtures, place
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_x87_transport import compare_x87, replay


def test_sysv_x87_transport_certificate() -> None:
    fixtures = certified_fixtures()
    with EXPORT.with_stem(f"{EXPORT.stem}_basis").open(
        encoding="utf-8", newline=""
    ) as stream:
        basis = list(csv.reader(stream))
    with EXPORT.open(encoding="utf-8", newline="") as stream:
        expanded = list(csv.reader(stream))
    assert len(fixtures) == 8
    assert len(basis) == 6
    assert all(row in expanded for row in basis)
    assert {tuple(row[2:]) for row in basis} == {tuple(row[2:]) for row in expanded}
    assert place(State(2, 5, 17), Shape.COMPLEX) == (
        ("m18", "m19", "m20", "m21"),
        State(2, 5, 22),
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("gcc", "castxml"), ("clang", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("gcc", "clang", "castxml", "readelf")),
    reason="requires SysV AMD64 glibc, GCC, Clang, CastXML and GNU readelf",
)
def test_sysv_x87_transport_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    captures = [
        replay(tmp_path / standard, compiler, standard) for standard in ("c17", "c++17")
    ]
    assert [capture["checks"] for capture in captures] == [8, 8]
    boundary = compare_x87(tmp_path / "compare", compiler, frontend)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_exits"] == [0, 1, 0]
    (tmp_path / "sysv-x87-transport-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "captures": captures, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
