# SPDX-License-Identifier: Apache-2.0
"""Match the C++ TLS lifecycle schedule against Lean and frozen clients."""

from __future__ import annotations

import csv
import json
import subprocess
from pathlib import Path
from shutil import which

import pytest

from abicheck.buildsource.source_extractors.clang_tls_first_return import (
    collect_tls_first_returns,
)
from abiforge.model.sysv_cxx_tls_lifecycle import PROFILES, RELEASED
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_tls_lifecycle import replay


def _table() -> dict[str, tuple[int, ...]]:
    fixture = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_tls_lifecycle.csv"
    with fixture.open() as stream:
        return {name: tuple(map(int, values)) for name, *values in csv.reader(stream)}


def test_sysv_cxx_tls_lifecycle_matches_lean() -> None:
    expected = [(profile.name, profile.observations) for profile in PROFILES]
    assert list(_table().items()) == expected
    assert len(PROFILES) == len(set(_table().values())) == 4


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(t) for t in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_sysv_cxx_tls_lifecycle_frozen_client(tmp_path: Path, compiler: str) -> None:
    report = replay(tmp_path / "tls-lifecycle", compiler=compiler)
    (tmp_path / f"elf-lifecycle-{compiler}.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    rows = report["rows"]
    assert {name: row["observations"] for name, row in rows.items()} == _table()
    assert {name for name, row in rows.items() if row["compatible"]} == {RELEASED.name}
    assert {row["L0"]["verdict"] for row in rows.values()} == {"UNCONFIRMED"}
    assert {row["L2"]["verdict"] for row in rows.values()} == {"NO_CHANGE"}
    for profile in PROFILES:
        reports = rows[profile.name]["L4+L5"]
        if profile.initial_value == RELEASED.initial_value:
            assert reports["verdict"] == "NO_CHANGE"
            assert reports["diagnostics"] == []
        else:
            assert reports["verdict"] == "COMPATIBLE_WITH_RISK"
            (change,) = reports["diagnostics"]
            assert change["kind"] == "source_scalar_history_return_changed"
            assert change["field_name"] == "first call in a thread"
            assert change["symbol"] == "tls_step"
    assert {row["trace"][-1] for row in rows.values()} == {2}
    assert {tuple(row["elf"]["imports"]) for row in rows.values()} == {
        tuple(report["released"]["imports"])
    }


@pytest.mark.integration
@pytest.mark.skipif(not which("clang++"), reason="requires Clang AST JSON")
def test_tls_first_return_requires_private_initialization() -> None:
    source = r"""
namespace {
volatile int safe_seed = 17;
volatile int exposed_seed = 29;

int read_safe() { return safe_seed; }
int read_exposed() { return exposed_seed; }

struct Safe { int count = read_safe(); };
struct Exposed { int count = read_exposed(); };
struct Override {
    int count = 17;
    Override() { count = 47; }
};

thread_local Safe good;
thread_local Exposed escaped;
thread_local Override constructed;
}
extern "C" volatile int* set_seed() { return &exposed_seed; }
extern "C" int safe() { return good.count++; }
extern "C" int externally_mutable() { return escaped.count++; }
extern "C" int user_constructed() { return constructed.count++; }
"""
    ast = subprocess.run(
        [
            "clang++",
            "--target=x86_64-linux-gnu",
            "-std=c++17",
            "-x",
            "c++",
            "-fsyntax-only",
            "-Xclang",
            "-ast-dump=json",
            "-",
        ],
        text=True,
        input=source.replace(
            "int count = read_safe();\n    Override()",
            "int count = 17;\n    Override()",
        ),
        capture_output=True,
        check=True,
        timeout=30,
    )
    assert collect_tls_first_returns(json.loads(ast.stdout)) == {
        "safe": {"thread:first": "17"}
    }
