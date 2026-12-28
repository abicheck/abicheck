# SPDX-License-Identifier: Apache-2.0
"""Compare glibc TLS scope replay against the Lean profile table."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_elf_tls_dlopen import PROFILES, REPRESENTATIVES
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_elf_tls_dlopen import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_elf_tls_dlopen.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_elf_tls_dlopen_matches_lean() -> None:
    expected = [
        [p.name, p.representative.name, str(p.changed).lower(), *map(str, p.observed)]
        for p in PROFILES
    ]
    assert _table() == expected
    assert (
        len({(p.symbolic, p.observed) for p in PROFILES}) == len(REPRESENTATIVES) == 6
    )


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang++", "ld.bfd", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_sysv_elf_tls_dlopen_frozen_bindings(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "tls-dlopen", compiler=compiler)
    (tmp_path / f"elf-dlopen-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    cases = report["cases"]
    assert len(cases) == 8
    for name, rep, changed, *values in _table():
        row = cases[name]
        assert report["representatives"][name] == rep
        assert row["replacement"] == tuple(map(int, values))
        assert row["changed"] == (changed == "true")
        assert row["L0"] == cases[rep]["L0"]

    early = cases["early-symbolic"]
    late = cases["late-symbolic"]
    assert early["L0"] == late["L0"]
    assert early["changed"] and not late["changed"]
    assert early["release"][:3] == (1, 1, 1)
    assert late["release"][:3] == (0, 1, 0)
