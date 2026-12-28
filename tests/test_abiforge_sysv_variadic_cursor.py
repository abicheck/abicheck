# SPDX-License-Identifier: Apache-2.0
"""Check the SysV variadic cursor certificate against native calls."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_variadic_cursor import EXPORT, Fixture, certified_fixtures
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_variadic_cursor import compare_variadic, replay


def _key(f: Fixture) -> tuple[object, ...]:
    al, gp, fp, _, *updates = f.trace()
    relative = tuple(
        (g - gp, s - fp, stack)
        for g, s, stack in zip(updates[::3], updates[1::3], updates[2::3], strict=True)
    )
    return f.payload, al - f.initial.sse, relative


def test_sysv_variadic_cursor_certificate() -> None:
    fixtures = certified_fixtures()
    assert len(fixtures) == 252
    by_name = {
        (str(f.initial.gp), str(f.initial.sse), str(f.initial.stack), str(f.payload)): f
        for f in fixtures
    }
    with EXPORT.with_stem(f"{EXPORT.stem}_basis").open(
        encoding="utf-8", newline=""
    ) as stream:
        reduced = list(csv.reader(stream))
    assert len(reduced) == 25
    chosen = []
    for gp, fp, stack, payload, *trace in reduced:
        f = by_name[(gp, fp, stack, payload)]
        assert trace == list(map(str, f.trace()))
        chosen.append(f)
    assert {_key(f) for f in chosen} == {_key(f) for f in fixtures}


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("gcc", "castxml"), ("clang", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("gcc", "clang", "castxml", "readelf")),
    reason="requires SysV AMD64 glibc, GCC, Clang, CastXML and GNU readelf",
)
def test_sysv_variadic_cursor_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    checks = [
        replay(tmp_path / standard, compiler, standard) for standard in ("c17", "c++17")
    ]
    assert [capture["checks"] for capture in checks] == [252, 252]
    boundary = compare_variadic(tmp_path / "compare", compiler, frontend)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_exits"] == [11, 23, 11]
    (tmp_path / "sysv-variadic-cursor-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "captures": checks, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
