# SPDX-License-Identifier: Apache-2.0
"""Check the bounded SysV stride model against GCC, Clang and ABI receipts."""

from __future__ import annotations

import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_flexible_callbacks import (
    certified_matrix as callback_matrix,
    compare_callback,
    replay as replay_callbacks,
)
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


def test_sysv_flexible_callbacks_certificate() -> None:
    full, basis = callback_matrix(), callback_matrix(compact=True)
    assert (len(full), len(basis)) == (16, 4)
    assert {tuple(row[4:]) for row in full} == {tuple(row[4:]) for row in basis}


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), [("gcc", "castxml"), ("clang", "clang")]
)
@pytest.mark.skipif(
    not native_glibc_version() or not which("readelf"),
    reason="requires SysV AMD64 glibc and GNU readelf",
)
def test_sysv_flexible_callbacks_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    if not which(compiler) or not which(frontend):
        pytest.skip(f"requires {compiler} and its {frontend} frontend")
    native = [
        replay_callbacks(tmp_path / lang, compiler, lang) for lang in ("c17", "gnu++17")
    ]
    assert [(r["native_signatures"], r["certified_transitions"]) for r in native] == [
        (4, 16)
    ] * 2
    boundary = {}
    for name, signature, exit_code in (
        ("argument", ("s", "i"), 29),
        ("result", ("i", "s"), 31),
        ("both", ("s", "s"), 31),
    ):
        receipt = compare_callback(tmp_path / name, compiler, frontend, signature)
        assert receipt["L0"] == "NO_CHANGE"
        assert receipt["L2"] == "BREAKING"
        assert receipt["control"] == "NO_CHANGE"
        assert receipt["frozen_exits"] == [17, exit_code, 17]
        boundary[name] = receipt
    (tmp_path / "sysv-flexible-callbacks-summary.json").write_text(
        json.dumps(
            {"frontend": frontend, "native": native, "boundary": boundary}, indent=2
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
