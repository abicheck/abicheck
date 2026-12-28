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
    expected = {
        str(width): count if _host_supports(width) else 0
        for width, count in ((16, 24), (32, 72), (64, 120))
    }
    for capture in native:
        assert capture["compiled"] == 216
        assert capture["checks"] == expected
    # Verify the fallback oracle on hosts that can also run the wide cases.
    for width in (32, 64):
        assert _compiler_alignment(tmp_path / "c17" / f"observe-{width}") >= width
    boundary = compare_vector(tmp_path / "compare", compiler, frontend)
    assert boundary["frozen_exits"] == ([11, 23, 11] if _host_supports(32) else None)
    assert boundary["control_compiler"] != compiler
    (tmp_path / "sysv-vector-stack-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "captures": native, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
