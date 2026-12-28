# SPDX-License-Identifier: Apache-2.0
"""Compare native TLS binding in link-map namespaces with the Lean matrix."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_elf_tls_namespaces import PROFILES, REPRESENTATIVES
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_elf_tls_namespaces import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_elf_tls_namespaces.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_elf_tls_namespaces_enumeration() -> None:
    table = _table()
    assert table == [
        [p.name, p.representative.name, str(p.changed).lower(), *map(str, p.trace)]
        for p in PROFILES
    ]
    assert len(table) == 54
    assert len({rep for _, rep, *_ in table}) == len(REPRESENTATIVES) == 24


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_elf_tls_namespaces_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "tls-namespaces", compiler=compiler)
    (tmp_path / f"elf-namespaces-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    assert len(report["baselines"]) == 6
    rows = report["rows"]
    assert len(rows) == 54
    for name, rep, changed, *obs in _table():
        assert rows[name] == rows[rep]
        assert report["representatives"][name] == rep
        assert rows[name]["trace"] == tuple(map(int, obs))
        assert rows[name]["compatible"] == (changed == "false")

    shared = rows["new-shared/left/default-symbolic"]
    isolated = rows["new-isolated/left/default-symbolic"]
    assert shared["L0"] == isolated["L0"]
    assert not shared["compatible"]
    assert isolated["compatible"]
    assert (
        shared["trace"][2:]
        == isolated["trace"][2:]
        == (0, 17, 29, 41, 59, 0, 17, 29, 41, 59)
    )
    assert rows["new-shared/left/default-default"]["trace"][:5] == (0, 1, 1, 17, 17)
    assert rows["new-isolated/left/default-default"]["trace"][:5] == (0, 0, 0, 17, 29)
