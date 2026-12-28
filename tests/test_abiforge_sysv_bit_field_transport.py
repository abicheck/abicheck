# SPDX-License-Identifier: Apache-2.0
"""Cross-check the SysV bit-field transport certificate and frozen client."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_aggregate_classification import result_registers
from abiforge.model.sysv_bit_field_transport import EXPORT, certified_fixtures
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_bit_field_transport import compare_bit_field, replay


def test_sysv_bit_field_transport_certificate() -> None:
    layouts = certified_fixtures()
    with EXPORT.open(newline="", encoding="utf-8") as stream:
        full = list(csv.reader(stream))
    with EXPORT.with_stem(f"{EXPORT.stem}_basis").open(
        newline="", encoding="utf-8"
    ) as stream:
        basis = list(csv.reader(stream))
    assert len(basis) == 8
    assert all(row in full for row in basis)
    assert {layouts[row[0]].transport for row in basis} == {
        record.transport for record in layouts.values()
    }
    with EXPORT.with_stem(f"{EXPORT.stem}_result_basis").open(
        newline="", encoding="utf-8"
    ) as stream:
        result_basis = list(csv.reader(stream))
    assert len(result_basis) == 7
    assert all(row in full for row in result_basis)
    assert {result_registers(layouts[row[0]].transport) for row in result_basis} == {
        ("rax",),
        ("xmm0",),
        ("rax", "rdx"),
        ("rax", "xmm0"),
        ("xmm0", "rax"),
        ("xmm0", "xmm1"),
        None,
    }
    before, after = layouts["same-word"], layouts["width-edit"]
    assert (before.size, before.alignment, before.transport) == (
        after.size,
        after.alignment,
        after.transport,
    )
    assert (before.fields[1][1], after.fields[1][1]) == (7, 8)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("gcc", "castxml"), ("clang", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version() or not which("readelf"),
    reason="requires SysV AMD64 glibc and GNU readelf",
)
def test_sysv_bit_field_transport_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler) or (frontend == "castxml" and not which("castxml")):
        pytest.skip(f"requires {compiler} and its {frontend} frontend")
    captures = [
        replay(tmp_path / standard, compiler, standard) for standard in ("c17", "c++17")
    ]
    assert [(row["layouts"], row["arguments"], row["results"]) for row in captures] == [
        (11, 55, 11)
    ] * 2
    boundary = compare_bit_field(tmp_path / "boundary", compiler, frontend)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_exits"] == [22, 11, 22]
    assert boundary["findings"] == [
        "FIELD_BITFIELD_CHANGED",
        "TYPE_FIELD_OFFSET_CHANGED",
    ]
    (tmp_path / "sysv-bit-field-transport-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "captures": captures, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
