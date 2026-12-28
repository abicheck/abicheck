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
    PACKED_EXPORT,
    PACKED_FIXTURES,
    certified_basis,
    certified_fixtures,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_bit_field_transport import (
    compare_bit_field,
    compare_nested_bit_field,
    compare_packed_bit_field,
    replay,
)
from abiforge.run.sysv_signed_bit_fields import (
    certified_probes as signed_probes,
    compare_signedness,
    replay as replay_signed,
)
from abiforge.run.sysv_union_bit_fields import (
    certified_schedule as union_schedule,
    compare_barrier as compare_union_barrier,
    compare_named as compare_union_named,
    replay as replay_union_bits,
)
from abiforge.run.sysv_unnamed_bit_fields import (
    certified_schedule as unnamed_schedule,
    frozen_clients as unnamed_clients,
    replay as replay_unnamed,
)


@pytest.mark.parametrize("profile", ["flat", "nested", "packed"])
def test_sysv_bit_field_transport_certificate(profile: str) -> None:
    path, fixtures = {
        "flat": (EXPORT, FIXTURES),
        "nested": (NESTED_EXPORT, NESTED_FIXTURES),
        "packed": (PACKED_EXPORT, PACKED_FIXTURES),
    }[profile]
    layouts = certified_fixtures(path, fixtures, packed=profile == "packed")
    basis = certified_basis(path.with_stem(f"{path.stem}_basis"), layouts)
    assert len(basis) == (10 if profile == "packed" else 8)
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
    if profile == "packed":
        before, after = layouts["unaligned-edit"], layouts["aligned-edit"]
        assert (
            (before.size, before.alignment) == (after.size, after.alignment) == (16, 1)
        )
        assert (before.transport.payload, after.transport.payload) == (None, "ii")
        assert (before.fields[1].start, after.fields[1].start) == (40, 32)
        assert tuple(layouts["cross-eightbytes"].fields[1].lanes()) == (0, 1)
    elif profile == "nested":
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
@pytest.mark.parametrize("profile", ["flat", "nested", "packed"])
@pytest.mark.skipif(
    not native_glibc_version() or not which("readelf"),
    reason="requires SysV AMD64 glibc and GNU readelf",
)
def test_sysv_bit_field_transport_replay(
    tmp_path: Path, compiler: str, frontend: str, profile: str
) -> None:
    if not which(compiler) or (frontend == "castxml" and not which("castxml")):
        pytest.skip(f"requires {compiler} and its {frontend} frontend")
    nested, packed = profile == "nested", profile == "packed"
    captures = [
        replay(tmp_path / standard, compiler, standard, nested=nested, packed=packed)
        for standard in ("c17", "c++17")
    ]
    full = (13, 65, 13) if packed else (11, 55, 11)
    assert [(row["layouts"], row["arguments"], row["results"]) for row in captures] == [
        full
    ] * 2
    compare = {
        "flat": compare_bit_field,
        "nested": compare_nested_bit_field,
        "packed": compare_packed_bit_field,
    }[profile]
    boundary = compare(tmp_path / "boundary", compiler, frontend)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    compact = None
    if nested or packed:
        assert boundary["frozen_exits"] == [13, 23, 13]
        assert boundary["recompiled_exit"] == 13
        assert boundary["findings"] == (
            ["FIELD_BITFIELD_CHANGED"] if packed else []
        ) + [
            "TYPE_FIELD_OFFSET_CHANGED",
            "VALUE_ABI_TRAIT_CHANGED",
        ]
        compact = replay(
            tmp_path / "compact",
            compiler,
            "c17",
            nested=nested,
            packed=packed,
            compact=True,
        )
        minimum = (10, 50, 7) if packed else (8, 40, 7)
        assert (compact["layouts"], compact["arguments"], compact["results"]) == minimum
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
                "profile": profile,
                "captures": captures,
                "compact": compact,
                "boundary": boundary,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def test_sysv_bit_field_transport_certificate_unnamed() -> None:
    assert unnamed_schedule() == [
        (0, 8, 4, "s", "s"),
        (8, 8, 4, "i", "s"),
        (32, 8, 4, "i", "s"),
    ]
    assert [row[0] for row in unnamed_schedule(compact=True)] == [0, 8]


def test_sysv_bit_field_transport_certificate_union() -> None:
    assert union_schedule(compact=True) == [
        ("absent", 8, 8, "s", "s"),
        ("0", 8, 8, "i", "s"),
        ("1", 8, 8, "i", "i"),
    ]
    assert {row[3:] for row in union_schedule()} == {("s", "s"), ("i", "s"), ("i", "i")}


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), [("gcc", "castxml"), ("clang", "clang")]
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("gcc", "clang", "readelf")),
    reason="requires SysV AMD64 glibc, GCC, Clang and GNU readelf",
)
def test_sysv_bit_field_transport_replay_union(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(frontend):
        pytest.skip(f"requires the {frontend} frontend")
    captures = [
        replay_union_bits(tmp_path / language, compiler, language)
        for language in ("c17", "c++17")
    ]
    assert [(row["arguments"], row["results"]) for row in captures] == [(6, 6)] * 2
    compact = replay_union_bits(tmp_path / "compact", compiler, "c17", compact=True)
    assert (compact["arguments"], compact["results"]) == (3, 3)
    named = compare_union_named(tmp_path / "named", compiler, frontend)
    barrier = compare_union_barrier(tmp_path / "barrier", compiler, frontend)
    assert named["L2"] == "BREAKING"
    assert barrier["L2"] == "NO_CHANGE"
    assert barrier["frozen_client_verdict"] == "BREAKING"
    for result in (named, barrier):
        assert result["control"] == "NO_CHANGE"
        assert result["frozen_exits"] == [11, 23, 11]
    (tmp_path / "sysv-union-bit-field-transport-summary.json").write_text(
        json.dumps(
            {
                "frontend": frontend,
                "captures": captures,
                "compact": compact,
                "named": named,
                "barrier": barrier,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def test_sysv_bit_field_transport_certificate_signed() -> None:
    probes = signed_probes()
    assert len(probes) == len(set(probes)) == 11
    assert (5, 31, -1, 31) in probes
    assert (32, 2147483648, -2147483648, 2147483648) in probes


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), [("gcc", "castxml"), ("clang", "clang")]
)
@pytest.mark.skipif(
    not native_glibc_version() or not which("readelf"),
    reason="requires SysV AMD64 glibc and GNU readelf",
)
def test_sysv_bit_field_transport_replay_signed(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler) or not which(frontend):
        pytest.skip(f"requires {compiler} and its {frontend} frontend")
    captures = [
        replay_signed(tmp_path / language, compiler, language)
        for language in ("c17", "c++17")
    ]
    assert [(row["argument_checks"], row["result_checks"]) for row in captures] == [
        (22, 22)
    ] * 2
    boundary = compare_signedness(tmp_path / "frozen", compiler, frontend)
    assert boundary["L0"] == "NO_CHANGE"
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_exits"] == [31, 63, 31]
    (tmp_path / "sysv-signed-bit-field-transport-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "captures": captures, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )


@pytest.mark.integration
@pytest.mark.parametrize("frontend", ["castxml", "clang"])
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("gcc", "clang", "readelf")),
    reason="requires SysV AMD64 glibc, GCC, Clang and GNU readelf",
)
def test_sysv_bit_field_transport_replay_unnamed(tmp_path: Path, frontend: str) -> None:
    if not which(frontend):
        pytest.skip(f"requires the {frontend} frontend")
    captures = [
        replay_unnamed(tmp_path / f"{cc}-{language}", cc, language)
        for cc in ("gcc", "clang")
        for language in ("c17", "c++17")
    ]
    assert [(row["arguments"], row["results"]) for row in captures] == [(3, 3)] * 4
    boundary = unnamed_clients(tmp_path / "frozen", frontend)
    assert [
        (row["width"], row["old"], row["L2"], row["frozen_exits"]) for row in boundary
    ] == [
        (0, "gcc", "NO_CHANGE", [13, 13, 13]),
        (0, "clang", "NO_CHANGE", [13, 13, 13]),
        (8, "gcc", "NO_CHANGE", [13, 23, 13]),
        (8, "clang", "NO_CHANGE", [13, 23, 13]),
    ]
    assert [row["frozen_client_verdict"] for row in boundary] == [
        "NO_CHANGE",
        "NO_CHANGE",
        "BREAKING",
        "BREAKING",
    ]
    (tmp_path / "sysv-unnamed-bit-field-transport-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "captures": captures, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
