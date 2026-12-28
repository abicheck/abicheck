# SPDX-License-Identifier: Apache-2.0
"""Match the bounded TLS hook version matrix against Lean and glibc."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_tls_hook import HOOK
from abiforge.model.sysv_cxx_tls_hook_versions import PROVIDERS
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tls_hook_versions import replay


def _table() -> list[list[str]]:
    fixture = (
        Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tls_hook_versions.csv"
    )
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_tls_hook_versions_match_lean() -> None:
    assert _table() == [
        [
            p.name,
            str(p.required_exit),
            str(int(p.weak_first is None)),
            "-" if p.weak_first is None else str(p.weak_first),
            str(p.default_first),
        ]
        for p in PROVIDERS
    ]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang++", "nm", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_sysv_cxx_tls_hook_versions_frozen_clients(
    tmp_path: Path, compiler: str
) -> None:
    root = tmp_path / "versions"
    report = replay(root, compiler=compiler)
    (tmp_path / f"elf-hook-versions-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    assert set(report["frozen"]) == {"required", "weak", "lookup"}
    rows = report["rows"]
    assert len(rows) == 4
    signatures = set()
    for name, req_status, weak_status, weak_first, default_result in _table():
        row = rows[name]
        assert row["required"]["exit"] == int(req_status)
        assert row["weak"]["exit"] == int(weak_status)
        assert row["weak"]["values"] == (
            () if weak_first == "-" else (int(weak_first), int(weak_first))
        )
        assert row["default"] == int(default_result)
        signature = tuple(
            (record["kind"], record["symbol"]) for record in row["L0"]["diagnostics"]
        )
        signatures.add(signature)
        assert signature == tuple(
            (record["kind"], record["symbol"])
            for record in row["sectionless"]["diagnostics"]
        )
        assert (root / "sectionless" / name / "libpilot.so").is_file()
    assert len(signatures) == 4
    assert (
        f"undefined symbol: {HOOK}, version TLS_INIT_1"
        in rows["legacy-binding-removed"]["required"]["diagnostic"]
    )
    assert (
        "version `TLS_INIT_1' not found"
        in rows["legacy-node-removed"]["weak"]["diagnostic"]
    )
