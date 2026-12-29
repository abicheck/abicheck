# SPDX-License-Identifier: Apache-2.0
"""Check GNU unique guard sharing against Lean, ELF and frozen clients."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_guard_sharing import GUARD, PROFILES, STORAGE, Profile
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_guard_sharing import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_guard_sharing.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_guard_sharing_matches_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.localized).lower(),
            str(p.trace != Profile(False, p.separate, p.right_first).trace).lower(),
            *map(str, p.trace),
        ]
        for p in PROFILES
    ]
    assert len({(removed, *trace) for _, removed, _, *trace in _table()}) == 8
    assert len({tuple(trace) for _, _, _, *trace in _table()}) == 6


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_guard_sharing_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "guard-sharing", client_compiler=compiler)
    rows = report["rows"]
    assert len(rows) == 8
    for name, removed, broken, *trace in _table():
        row = rows[name]
        assert row["provider"] == ("local" if removed == "true" else "unique")
        assert row["trace"] == tuple(map(int, trace))
        assert row["compatible"] == (broken == "false")
    unique, local = (report["providers"][name] for name in ("unique", "local"))
    assert unique["elf"]["symbols"] == {GUARD: "GNU_UNIQUE", STORAGE: "GNU_UNIQUE"}
    assert local["elf"]["symbols"] == {STORAGE: "GNU_UNIQUE"}
    assert unique["L0"] == {"verdict": "UNCONFIRMED", "diagnostics": []}
    assert unique["L2"]["verdict"] == "NO_CHANGE"
    assert local["L0"]["verdict"] == local["L2"]["verdict"] == "BREAKING"
    changes = [
        next(c for c in local[level]["diagnostics"] if c["symbol"] == GUARD)
        for level in ("L0", "L2")
    ]
    assert all(c["kind"] == "var_removed_elf_only" for c in changes)
    assert changes[0]["description"] == (
        "Removed exported symbol (public declaration not verified from headers): "
        + GUARD
    )
    assert changes[1]["description"] == (
        "Removed exported symbol not declared in any public header; only a consumer "
        "that bound it outside the public headers (dlsym(), a private or hand-written "
        "prototype) is affected: " + GUARD
    )

    (tmp_path / f"guard-sharing-{compiler}-summary.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
