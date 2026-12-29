# SPDX-License-Identifier: Apache-2.0
"""Check destructor variant visibility separately from virtual ownership."""

from __future__ import annotations

import csv
import json
from itertools import product
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_destructors import (
    MASKS,
    POLICIES,
    exports,
    policy_name,
    traces,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_destructors import replay


def _table() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_destructors.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_destructor_schedules_match_lean() -> None:
    assert _table() == [
        ["exports", str(mask), str(mask != 7).lower(), *map(str, exports(mask))]
        for mask in MASKS
    ] + [
        [
            "lifetime",
            f"{policy_name(*old)}:{policy_name(*new)}",
            str(old != new).lower(),
            *(str(traces(*new)[index]) for index in (0, 1, 4, 3)),
        ]
        for old, new in product(POLICIES, repeat=2)
    ]


@pytest.mark.integration
@pytest.mark.parametrize("audit", (True, False), ids=("full", "compact"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf", "nm")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU binutils",
)
def test_cxx_frozen_destructor_variants_and_ownership(
    tmp_path: Path, audit: bool
) -> None:
    result = replay(tmp_path / "destructors", audit=audit)
    for kind, label, changed, *values in _table():
        expected = tuple(map(int, values))
        if kind == "exports":
            record = result["visibility"][label]
            assert record["symbols"] == expected
            assert record["l0"] == ("BREAKING" if changed == "true" else "UNCONFIRMED")
            assert record["virtual_lifetime"] == (
                (321, 3214, 0, 24, 83214, 24) if audit else (321, 3214)
            )
            assert record["linked_clients"] == (
                tuple(0 if bit else 127 for bit in expected) if audit else None
            )
        else:
            assert result["hidden_pairs"][label] == (changed == "true")
            record = result["hidden"][label.split(":")[1]]
            assert record["compact"] == expected[:2]
            assert record["reference"] == (
                (*expected[:2], 0, expected[3], *expected[2:]) if audit else None
            )
            assert record["l0"] == "UNCONFIRMED"
            assert record["l2"] == record["l4_l5"] == "NO_CHANGE"
    if audit:
        (tmp_path / "primary-destructor-summary.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8"
        )
