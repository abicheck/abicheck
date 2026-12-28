# SPDX-License-Identifier: Apache-2.0
"""Cross-check the SysV bit-field transport certificate and frozen client."""

from __future__ import annotations

import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_aggregate_classification import result_registers
from abiforge.model.sysv_bit_field_transport import (
    EXPORT,
    FIXTURES,
    NESTED_EXPORT,
    NESTED_FIXTURES,
    certified_basis,
    certified_fixtures,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_bit_field_transport import (
    compare_bit_field,
    compare_nested_bit_field,
    replay,
)


@pytest.mark.parametrize("nested", [False, True], ids=["flat", "nested"])
def test_sysv_bit_field_transport_certificate(nested: bool) -> None:
    path, fixtures = (NESTED_EXPORT, NESTED_FIXTURES) if nested else (EXPORT, FIXTURES)
    layouts = certified_fixtures(path, fixtures)
    basis = certified_basis(path.with_stem(f"{path.stem}_basis"), layouts)
    assert len(basis) == 8
    assert {layouts[name].transport for name in basis} == {
        record.transport for record in layouts.values()
    }
    result_basis = certified_basis(path.with_stem(f"{path.stem}_result_basis"), layouts)
    assert len(result_basis) == 7
    assert {result_registers(layouts[name].transport) for name in result_basis} == {
        ("rax",),
        ("xmm0",),
        ("rax", "rdx"),
        ("rax", "xmm0"),
        ("xmm0", "rax"),
        ("xmm0", "xmm1"),
        None,
    }
    if nested:
        before, after = (
            layouts["shifted-integer-integer"],
            layouts["shifted-integer-sse"],
        )
        assert (before.size, before.alignment) == (after.size, after.alignment)
        assert (before.transport.payload, after.transport.payload) == ("ii", "is")
        assert [leaf.start for leaf in layouts["array-stack-three"].fields] == [
            0,
            64,
            128,
        ]
    else:
        before, after = layouts["same-word"], layouts["width-edit"]
        assert (before.size, before.alignment, before.transport) == (
            after.size,
            after.alignment,
            after.transport,
        )
        assert (before.fields[1].start, after.fields[1].start) == (7, 8)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("gcc", "castxml"), ("clang", "clang"))
)
@pytest.mark.parametrize("nested", [False, True], ids=["flat", "nested"])
@pytest.mark.skipif(
    not native_glibc_version() or not which("readelf"),
    reason="requires SysV AMD64 glibc and GNU readelf",
)
def test_sysv_bit_field_transport_replay(
    tmp_path: Path, compiler: str, frontend: str, nested: bool
) -> None:
    if not which(compiler) or (frontend == "castxml" and not which("castxml")):
        pytest.skip(f"requires {compiler} and its {frontend} frontend")
    captures = [
        replay(tmp_path / standard, compiler, standard, nested=nested)
        for standard in ("c17", "c++17")
    ]
    assert [(row["layouts"], row["arguments"], row["results"]) for row in captures] == [
        (11, 55, 11)
    ] * 2
    compare = compare_nested_bit_field if nested else compare_bit_field
    boundary = compare(tmp_path / "boundary", compiler, frontend)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    compact = None
    if nested:
        assert boundary["frozen_exits"] == [13, 23, 13]
        assert boundary["recompiled_exit"] == 13
        assert boundary["findings"] == [
            "TYPE_FIELD_OFFSET_CHANGED",
            "VALUE_ABI_TRAIT_CHANGED",
        ]
        compact = replay(
            tmp_path / "compact", compiler, "c17", nested=True, compact=True
        )
        assert (compact["layouts"], compact["arguments"], compact["results"]) == (
            8,
            40,
            7,
        )
    else:
        assert boundary["frozen_exits"] == [22, 11, 22]
        assert boundary["recompiled_exit"] == 22
        assert boundary["findings"] == [
            "FIELD_BITFIELD_CHANGED",
            "TYPE_FIELD_OFFSET_CHANGED",
        ]
    (tmp_path / "sysv-bit-field-transport-summary.json").write_text(
        json.dumps(
            {
                "frontend": frontend,
                "nested": nested,
                "captures": captures,
                "compact": compact,
                "boundary": boundary,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
