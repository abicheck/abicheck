# SPDX-License-Identifier: Apache-2.0
"""Check old TLS client startup, reads and teardown against the Lean inventory."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_tls_hook_versions import RELEASED
from abiforge.model.sysv_cxx_tls_weak_need import CLIENTS, VARIANTS, client_name, trace
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tls_weak_need import replay


def _table() -> list[list[str]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tls_weak_need.csv"
    with fixture.open() as stream:
        return list(csv.reader(stream))


def test_sysv_cxx_tls_weak_need_enumeration() -> None:
    assert _table() == [
        [
            provider.name,
            client_name(*flags),
            str(provider.default_first),
            str(trace(provider, *flags) != trace(RELEASED, *flags)).lower(),
            *map(str, trace(provider, *flags)),
        ]
        for provider in VARIANTS
        for flags in CLIENTS
    ]
    assert len(_table()) == 20


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_tls_weak_need_frozen_clients(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "tls-weak-need", compiler=compiler)
    (tmp_path / f"elf-weak-need-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert len(report["release_clients"]) == 4
    schedule_client, default_probe = report["minimal_probes"]
    signatures = {
        (row["clients"][schedule_client]["trace"], row[default_probe])
        for row in rows.values()
    }
    assert len(signatures) == len(VARIANTS)

    for provider, client, default, broken, *trace_columns in _table():
        row = rows[provider]
        observed = row["clients"][client]
        assert row["default_lookup"] == int(default)
        assert observed["trace"] == tuple(map(int, trace_columns))
        assert observed["compatible"] == (broken == "false")

    missing_node = rows["legacy-node-removed"]["clients"]
    weak = missing_node["weak-need-weak-import"]
    assert weak["trace"] == (0, 0, 0, 0, 1)
    assert "weak version `TLS_INIT_1' not found" in weak["diagnostic"]
    strong = missing_node["weak-need-strong-import"]
    assert strong["trace"] == (127, -1, -1, -1, 1)
    assert "undefined symbol: _ZTH7cpp_tls, version TLS_INIT_1" in strong["diagnostic"]
    assert "weak version `TLS_INIT_1' not found" in strong["diagnostic"]
    assert "weak version" not in missing_node["hard-need-weak-import"]["diagnostic"]

    lifecycle = rows["legacy-without-registration"]
    assert lifecycle["L0"] == rows["released-default"]["L0"]
    assert lifecycle["L2"]["verdict"] == "NO_CHANGE"
    assert [
        (d["kind"], d["symbol"], d["description"])
        for d in lifecycle["L2"]["diagnostics"]
    ] == [
        (d["kind"], d["symbol"], d["description"])
        for d in rows["released-default"]["L2"]["diagnostics"]
    ]
    assert lifecycle["clients"]["weak-need-weak-import"]["trace"] == (0, 83, 83, 0, 0)
