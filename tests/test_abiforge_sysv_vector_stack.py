# SPDX-License-Identifier: Apache-2.0
"""Check full-width vector stack composition against native SysV callers."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_vector_stack import EXPORT, Fixture, certified_fixtures
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_aligned_results import (
    certified_fixtures as result_fixtures,
    compare_alignment as compare_result_alignment,
    replay as replay_aligned_results,
)
from abiforge.run.sysv_overaligned_records import (
    Fixture as AlignedFixture,
    certified_fixtures as aligned_fixtures,
    compare_alignment,
    replay as replay_aligned,
)
from abiforge.run.sysv_vector_stack import (
    _compiler_alignment,
    _host_supports,
    compare_vector,
    replay,
)


def _key(f: Fixture) -> tuple[object, ...]:
    locations, alignment, _ = f.trace()
    relative = tuple(
        tuple(
            (slot[0], int(slot[1:]) - (f.stack if slot[0] == "m" else 0))
            for slot in group
        )
        for group in locations
    )
    return f.first, f.second, alignment, relative


def test_sysv_vector_stack_certificate() -> None:
    fixtures = certified_fixtures()
    by_case = {(f.sse, f.stack, f.first, f.second): f for f in fixtures}
    assert len(by_case) == 216
    basis = EXPORT.with_stem(f"{EXPORT.stem}_basis")
    with basis.open(encoding="utf-8", newline="") as stream:
        reduced = list(csv.reader(stream))
    assert len(reduced) == 105
    chosen = []
    for sse, stack, first, second, required, *slots in reduced:
        f = by_case[int(sse), int(stack), int(first), int(second)]
        positions, alignment, _ = f.trace()
        assert [required, *slots] == [
            str(alignment),
            *("+".join(group) for group in positions),
        ]
        chosen.append(f)
    assert {_key(f) for f in chosen} == {_key(f) for f in fixtures}


def test_sysv_overaligned_record_stack_certificate() -> None:
    full, compact = aligned_fixtures(), aligned_fixtures(compact=True)
    assert (len(full), len(compact)) == (72, 54)

    def relative(f: AlignedFixture) -> tuple[int, ...]:
        return (f.first, f.second, *(index - f.spills for index in f.locations()))

    assert {relative(f) for f in full} == {relative(f) for f in compact}


def test_sysv_aligned_hidden_result_certificate() -> None:
    full, compact = result_fixtures(), result_fixtures(compact=True)
    assert (len(full), len(compact)) == (21, 12)
    assert {(f.old, f.new, f.accepts) for f in full} == {
        (f.old, f.new, f.accepts) for f in compact
    }


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), [("gcc", "castxml"), ("clang", "clang")]
)
@pytest.mark.skipif(
    not native_glibc_version() or not which("readelf"),
    reason="requires SysV AMD64 glibc and GNU readelf",
)
def test_sysv_aligned_hidden_result_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler) or not which(frontend):
        pytest.skip(f"requires {compiler} and its {frontend} frontend")
    native = [
        replay_aligned_results(tmp_path / lang, compiler, lang)
        for lang in ("c17", "c++17")
    ]
    assert [
        (
            row["native_callers"],
            row["native_callees"],
            row["frozen_phases"],
            row["rejections"],
        )
        for row in native
    ] == [(3, 3, 21, 6)] * 2
    compact = replay_aligned_results(
        tmp_path / "compact", compiler, "c17", compact=True
    )
    assert (compact["frozen_phases"], compact["rejections"]) == (12, 3)
    boundary = compare_result_alignment(tmp_path / "boundary", compiler, frontend)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_exits"] == [17, 29, 17]
    assert boundary["recompiled_exit"] == 17
    (tmp_path / "sysv-aligned-result-summary.json").write_text(
        json.dumps(
            {
                "frontend": frontend,
                "native": native,
                "compact": compact,
                "boundary": boundary,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), [("gcc", "castxml"), ("clang", "clang")]
)
@pytest.mark.skipif(
    not native_glibc_version() or not which("readelf"),
    reason="requires SysV AMD64 glibc and GNU readelf",
)
def test_sysv_overaligned_record_stack_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler) or not which(frontend):
        pytest.skip(f"requires {compiler} and its {frontend} frontend")
    native = [
        replay_aligned(tmp_path / lang, compiler, lang) for lang in ("c17", "c++17")
    ]
    assert [(row["direct"], row["sret"]) for row in native] == [(72, 72)] * 2
    compact = replay_aligned(tmp_path / "compact", compiler, "c17", compact=True)
    assert (compact["direct"], compact["sret"]) == (54, 54)
    boundary = {
        mode: compare_alignment(
            tmp_path / mode, compiler, frontend, hidden=mode == "sret"
        )
        for mode in ("direct", "sret")
    }
    for result in boundary.values():
        assert result["L2"] == "BREAKING"
        assert result["frozen_exits"] == [17, 29, 17]
    (tmp_path / "sysv-overaligned-records-summary.json").write_text(
        json.dumps(
            {
                "frontend": frontend,
                "native": native,
                "compact": compact,
                "boundary": boundary,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("gcc", "castxml"), ("clang", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(
        which(tool) for tool in ("gcc", "clang", "castxml", "readelf", "objdump")
    ),
    reason="requires SysV AMD64 glibc, GCC, Clang, CastXML and binutils",
)
def test_sysv_vector_stack_replay(tmp_path: Path, compiler: str, frontend: str) -> None:
    native = [
        replay(tmp_path / standard, compiler, standard) for standard in ("c17", "c++17")
    ]
    mixed = [
        replay(tmp_path / f"mixed-{standard}", compiler, standard, mixed_x87=True)
        for standard in ("c17", "c++20")
    ]
    expected = {
        str(width): count if _host_supports(width) else 0
        for width, count in ((16, 24), (32, 72), (64, 120))
    }
    for capture in [*native, *mixed]:
        assert capture["compiled"] == 216
        assert capture["checks"] == expected
    # Verify the fallback oracle on hosts that can also run the wide cases.
    for width in (32, 64):
        assert _compiler_alignment(tmp_path / "c17" / f"observe-{width}") >= width
    boundary = compare_vector(tmp_path / "compare", compiler, frontend)
    assert boundary["frozen_exits"] == ([11, 23, 11] if _host_supports(32) else None)
    assert boundary["control_compiler"] != compiler
    mixed_boundary = compare_vector(
        tmp_path / "mixed-compare", compiler, frontend, mixed_x87=True
    )
    assert mixed_boundary["frozen_exits"] == (
        [11, 37, 11] if _host_supports(32) else None
    )
    assert mixed_boundary["L0"] == "NO_CHANGE"
    assert mixed_boundary["L2"] == "BREAKING"
    assert mixed_boundary["control"] == "NO_CHANGE"
    assert mixed_boundary["verdict_floor"] == "L1"
    assert mixed_boundary["exact_header_diagnostic_floor"] == "L2"
    (tmp_path / "sysv-vector-stack-summary.json").write_text(
        json.dumps(
            {
                "frontend": frontend,
                "captures": native,
                "mixed_x87": mixed,
                "boundary": boundary,
                "mixed_boundary": mixed_boundary,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
