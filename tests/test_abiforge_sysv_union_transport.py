# SPDX-License-Identifier: Apache-2.0
"""Verify the admitted SysV INTEGER/SSE union composition independently."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_aggregate_classification import (
    UNION_EXPORT,
    UNION_FIXTURES,
    UNION_RETURN_EXPORT,
    certified_fixtures,
    certified_returns,
    result_registers,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_aggregate_classification import replay
from abiforge.run.sysv_aggregate_return import replay as replay_returns
from abiforge.run.sysv_union_transport import compare_union


def test_sysv_union_transport_certificate() -> None:
    layouts = certified_fixtures(UNION_EXPORT, UNION_FIXTURES)
    results = certified_returns(UNION_RETURN_EXPORT, UNION_FIXTURES)
    with UNION_EXPORT.with_stem(f"{UNION_EXPORT.stem}_basis").open(
        newline="", encoding="utf-8"
    ) as stream:
        argument_basis = list(csv.reader(stream))
    with UNION_RETURN_EXPORT.with_stem(f"{UNION_RETURN_EXPORT.stem}_basis").open(
        newline="", encoding="utf-8"
    ) as stream:
        return_basis = list(csv.reader(stream))
    assert len(argument_basis) == 8
    assert len(return_basis) == 7
    assert {layouts[row[0]].transport for row in argument_basis} == {
        entry.transport for entry in layouts.values()
    }
    assert {result_registers(results[row[0]].transport) for row in return_basis} == {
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
    not native_glibc_version() or not which("readelf"),
    reason="requires SysV AMD64 glibc and GNU readelf",
)
def test_sysv_union_transport_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler) or (frontend == "castxml" and not which("castxml")):
        pytest.skip(f"requires {compiler} and its {frontend} frontend")
    arguments = []
    results = []
    for standard in ("c17", "c++17"):
        arguments.append(
            replay(tmp_path / f"args-{standard}", compiler, standard, unions=True)
        )
        results.append(
            replay_returns(
                tmp_path / f"results-{standard}", compiler, standard, unions=True
            )
        )
    assert [(row["layouts"], row["captures"]) for row in arguments] == [(12, 135)] * 2
    assert [(row["layouts"], row["captures"]) for row in results] == [(12, 27)] * 2
    boundary = compare_union(tmp_path / "boundary", compiler, frontend)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_exits"] == [11, 23, 11]
    (tmp_path / "sysv-union-transport-summary.json").write_text(
        json.dumps(
            {
                "frontend": frontend,
                "arguments": arguments,
                "results": results,
                "boundary": boundary,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
