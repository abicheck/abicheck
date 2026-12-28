# SPDX-License-Identifier: Apache-2.0
"""Check the recursive SysV classifier against compiler-selected argument slots."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_aggregate_classification import EXPORT, certified_fixtures
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_aggregate_classification import replay
from abiforge.run.sysv_call_allocation import compare_rollback


def test_sysv_aggregate_classification_certificate() -> None:
    layouts = certified_fixtures()
    basis_path = EXPORT.with_name("sysv_aggregate_classification_basis.csv")
    with basis_path.open(encoding="utf-8", newline="") as stream:
        representatives = [row[0] for row in csv.reader(stream)]
    assert len(representatives) == 8
    assert {layouts[name].transport for name in representatives} == {
        row.transport for row in layouts.values()
    }
    first, second = "shifted-integer-integer", "shifted-integer-sse"
    assert layouts[first].transport.payload == "ii"
    assert layouts[second].transport.payload == "is"


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("gcc", "castxml"), ("clang", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("gcc", "clang", "castxml", "readelf")),
    reason="requires SysV AMD64 glibc, GCC, Clang, CastXML and GNU readelf",
)
def test_sysv_aggregate_classification_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    captures = [
        replay(tmp_path / standard, compiler, standard) for standard in ("c17", "c++17")
    ]
    for capture in captures:
        assert capture["layouts"] == 13
        assert capture["captures"] == 65
    boundary = compare_rollback(tmp_path / "compare", compiler, frontend, nested=True)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_control"] == 41
    (tmp_path / "sysv-aggregate-classification-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "captures": captures, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
