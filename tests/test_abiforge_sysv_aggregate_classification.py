# SPDX-License-Identifier: Apache-2.0
"""Check the recursive SysV classifier against compiler-selected argument slots."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_aggregate_classification import (
    EXPORT,
    PACKED_EXPORT,
    PACKED_FIXTURES,
    RETURN_EXPORT,
    certified_fixtures,
    certified_returns,
    result_registers,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_aggregate_classification import replay
from abiforge.run.sysv_aggregate_return import compare_return, replay as replay_returns
from abiforge.run.sysv_call_allocation import compare_rollback


@pytest.mark.parametrize(("packed", "count"), ((False, 8), (True, 5)))
def test_sysv_aggregate_classification_certificate(packed: bool, count: int) -> None:
    path = PACKED_EXPORT if packed else EXPORT
    layouts = (
        certified_fixtures(path, PACKED_FIXTURES) if packed else certified_fixtures()
    )
    basis_path = path.with_stem(f"{path.stem}_basis")
    with basis_path.open(encoding="utf-8", newline="") as stream:
        representatives = list(csv.reader(stream))
    with path.open(encoding="utf-8", newline="") as stream:
        full_rows = list(csv.reader(stream))
    assert len(representatives) == count
    assert all(row in full_rows for row in representatives)
    assert {layouts[row[0]].transport for row in representatives} == {
        row.transport for row in layouts.values()
    }
    if packed:
        aligned, unaligned = layouts["aligned-double"], layouts["unaligned-double"]
        assert (aligned.size, aligned.alignment) == (
            unaligned.size,
            unaligned.alignment,
        )
        assert aligned.transport.payload == "si"
        assert unaligned.transport.payload is None
    else:
        assert layouts["shifted-integer-integer"].transport.payload == "ii"
        assert layouts["shifted-integer-sse"].transport.payload == "is"


@pytest.mark.integration
@pytest.mark.parametrize("packed", (False, True), ids=("natural", "packed"))
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("gcc", "castxml"), ("clang", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("gcc", "clang", "castxml", "readelf")),
    reason="requires SysV AMD64 glibc, GCC, Clang, CastXML and GNU readelf",
)
def test_sysv_aggregate_classification_replay(
    tmp_path: Path, compiler: str, frontend: str, packed: bool
) -> None:
    captures = [
        replay(tmp_path / standard, compiler, standard, packed=packed)
        for standard in ("c17", "c++17")
    ]
    for capture in captures:
        assert capture["layouts"] == (8 if packed else 13)
        assert capture["captures"] == (40 if packed else 65)
    boundary = compare_rollback(
        tmp_path / "compare", compiler, frontend, nested=True, packed=packed
    )
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_control"] == 41
    if packed:
        assert boundary["frozen_incompatible_exit"] == 1
        assert captures[0]["packed_array_route"] == captures[1]["packed_array_route"]
    prefix = "sysv-packed" if packed else "sysv"
    (tmp_path / f"{prefix}-aggregate-classification-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "captures": captures, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )


def test_sysv_aggregate_return_certificate() -> None:
    layouts = certified_returns()
    with RETURN_EXPORT.open(encoding="utf-8", newline="") as stream:
        full_rows = list(csv.reader(stream))
    with RETURN_EXPORT.with_stem(f"{RETURN_EXPORT.stem}_basis").open(
        encoding="utf-8", newline=""
    ) as stream:
        basis = list(csv.reader(stream))
    assert len(basis) == 7
    assert all(row in full_rows for row in basis)
    assert {result_registers(layouts[row[0]].transport) for row in basis} == {
        ("rax",),
        ("xmm0",),
        ("rax", "rdx"),
        ("rax", "xmm0"),
        ("xmm0", "rax"),
        ("xmm0", "xmm1"),
        None,
    }


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("gcc", "castxml"), ("clang", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("gcc", "clang", "castxml", "readelf")),
    reason="requires SysV AMD64 glibc, GCC, Clang, CastXML and GNU readelf",
)
def test_sysv_aggregate_return_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    captures = [
        replay_returns(tmp_path / standard, compiler, standard)
        for standard in ("c17", "c++17")
    ]
    assert [capture["layouts"] for capture in captures] == [22, 22]
    boundary = compare_return(tmp_path / "compare", compiler, frontend)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_exits"] == [0, 1, 0]
    (tmp_path / "sysv-aggregate-return-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "captures": captures, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
