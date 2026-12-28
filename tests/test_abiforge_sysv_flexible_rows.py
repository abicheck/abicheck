# SPDX-License-Identifier: Apache-2.0
"""Check the bounded SysV stride model against GCC, Clang and ABI receipts."""

from __future__ import annotations

import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_flexible_rows import (
    Fixture,
    certified_fixtures,
    compare_stride,
    replay,
)


def test_sysv_flexible_rows_certificate() -> None:
    full, basis = certified_fixtures(), certified_fixtures(compact=True)
    assert (len(full), len(basis)) == (96, 28)

    def key(f: Fixture) -> tuple[int, int, bool]:
        old, new = f.positions()
        return f.old, f.new, old == new

    assert {key(f) for f in full} == {key(f) for f in basis}


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), [("gcc", "castxml"), ("clang", "clang")]
)
@pytest.mark.skipif(
    not native_glibc_version() or not which("readelf"),
    reason="requires SysV AMD64 glibc and GNU readelf",
)
def test_sysv_flexible_rows_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler) or not which(frontend):
        pytest.skip(f"requires {compiler} and its {frontend} frontend")
    native = [
        replay(tmp_path / language, compiler, language)
        for language in ("c17", "gnu++17")
    ]
    assert [(n["cases"], n["moved"]) for n in native] == [(96, 48)] * 2
    reduced = replay(tmp_path / "compact", compiler, "c17", compact=True)
    assert (reduced["cases"], reduced["moved"]) == (28, 12)
    boundary = compare_stride(tmp_path / "boundary", compiler, frontend)
    assert (boundary["L0"], boundary["L2"], boundary["control"]) == (
        "NO_CHANGE",
        "BREAKING",
        "NO_CHANGE",
    )
    assert boundary["frozen_exits"] == [17, 29, 17]
    assert boundary["recompiled_exit"] == 17
    (tmp_path / "sysv-flexible-rows-summary.json").write_text(
        json.dumps(
            {
                "frontend": frontend,
                "native": native,
                "compact": reduced,
                "boundary": boundary,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
