# SPDX-License-Identifier: Apache-2.0
"""Check namespace-local TLS close and reload against frozen executable results."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_tls_namespace_close import PROFILES, REPRESENTATIVES
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tls_namespace_close import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tls_namespace_close.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_tls_namespace_close_enumeration() -> None:
    table = _table()
    assert table == [
        [p.name, p.representative.name, str(p.changed).lower(), *map(str, p.trace)]
        for p in PROFILES
    ]
    assert len(table) == 16
    assert len({rep for _, rep, *_ in table}) == len(REPRESENTATIVES) == 10


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("gcc", "g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_tls_namespace_close_frozen_client(
    tmp_path: Path, compiler: str
) -> None:
    report = replay(tmp_path / "namespace-close", compiler=compiler)
    (tmp_path / f"elf-namespace-close-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    assert len(report["release_traces"]) == 4
    rows = report["rows"]
    assert len(rows) == 16
    for name, rep, broken, *obs in _table():
        row = rows[name]
        assert report["representatives"][name] == row["representative"] == rep
        assert row["trace"] == rows[rep]["trace"] == tuple(map(int, obs))
        assert row["compatible"] == (broken == "false")

    base = rows["base/registered-unloadable/ordinary-open"]["trace"]
    new = rows["new/registered-unloadable/ordinary-open"]["trace"]
    assert base == (1, 1, 1, 0, 1, 1, 12, 0, 0, 12)
    assert new == (0, 0, 1, 0, 0, 1, 0, 1, 1, 0)
    linked = rows["base/registered-nodelete/ordinary-open"]
    linked_and_runtime = rows["base/registered-nodelete/runtime-nodelete"]
    assert linked["trace"] == linked_and_runtime["trace"]
    assert not linked["compatible"]
    assert linked_and_runtime["compatible"]
    providers = report["providers"]
    for level in ("L0", "L2", "L4+L5"):
        assert (
            providers["registered-unloadable"][level]
            == providers["skipped-unloadable"][level]
        )
