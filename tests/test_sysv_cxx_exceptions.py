# SPDX-License-Identifier: Apache-2.0
"""Audit catch selection and unwinding through a shared library."""

from __future__ import annotations

import csv
import json
from itertools import product
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_cxx_exceptions import (
    ACCESS_MODES,
    CATCH_MODES,
    EXPORTED_CATCH,
    RELEASED,
    RETHROWS,
    VARIANTS,
    Access,
    base_match,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_exceptions import (
    replay,
    replay_base_catches,
    replay_nested_rethrow,
)


def _lean_plan() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_exceptions.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_exception_schedule_matches_lean() -> None:
    plan = _lean_plan()
    assert len(plan) == 36
    assert len({row[0] for row in plan}) == 36
    expected = []
    for old, new in product(VARIANTS, repeat=2):
        observations = zip(old.observations, new.observations, strict=True)
        expected.append(
            [
                f"{old.name}:{new.name}",
                str(old == new).lower(),
                *(str(value) for pair in observations for value in pair),
            ]
        )
    assert plan == expected
    assert sum(label == "true" for _, label, *_ in plan) == 6


@pytest.mark.integration
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_frozen_cxx_exception_and_cleanup_replay(tmp_path: Path) -> None:
    result = replay(tmp_path / "exceptions")
    assert result["native_pairs"] == {
        name: label == "true" for name, label, *_ in _lean_plan()
    }
    rows = result["rows"]
    assert rows[RELEASED.name]["observations"] == (17, 2)
    assert rows["fallback-during-unwind"]["observations"] == (0, 2)
    assert rows["typed-before-throw"]["observations"] == (17, 1)
    assert rows["typed-omitted"]["observations"] == (17, 0)
    assert all(row["handlers"] == 1 for row in rows.values())
    assert all(row["l0"] == "UNCONFIRMED" for row in rows.values())
    assert all(row["l2"] == row["l4_l5"] == "NO_CHANGE" for row in rows.values())


def _base_plan() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_base_catches.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_base_catch_schedule_matches_lean() -> None:
    assert _base_plan() == [
        [
            f"{old}-to-{new}",
            str(old == Access.PUBLIC and new != Access.PUBLIC).lower(),
            str(ACCESS_MODES.index(new) > ACCESS_MODES.index(old)).lower(),
            str(base_match(old)),
            str(base_match(new)),
        ]
        for old, new in product(ACCESS_MODES, repeat=2)
    ]


@pytest.mark.integration
@pytest.mark.parametrize("mode", CATCH_MODES)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_frozen_cxx_base_catch_replay(tmp_path: Path, mode: str) -> None:
    rows = replay_base_catches(tmp_path / mode, mode)["rows"]
    plan = _base_plan()
    assert set(rows) == {name for name, *_ in plan}
    for name, lost, narrowed, old_match, new_match in plan:
        row = rows[name]
        exported_loss = lost == "true" and mode == EXPORTED_CATCH
        expected_header = (
            "BREAKING"
            if exported_loss
            else ("API_BREAK" if narrowed == "true" else "NO_CHANGE")
        )
        assert row["lost"] == (lost == "true")
        assert row["matches"] == (int(old_match), int(new_match))
        expected_elf = (
            "BREAKING"
            if exported_loss
            else ("NO_CHANGE" if row["elf_identical"] else "UNCONFIRMED")
        )
        assert row["l0"] == expected_elf
        assert row["l2"] == expected_header


def _rethrow_plan() -> list[list[str]]:
    path = Path(__file__).parents[1] / "formal/fixtures/sysv_cxx_rethrows.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


def test_cxx_nested_rethrow_schedule_matches_lean() -> None:
    plan = _rethrow_plan()
    assert plan == [
        [
            f"{old.name}:{new.name}",
            str(old == new).lower(),
            *(
                str(value)
                for pair in zip(old.observations, new.observations, strict=True)
                for value in pair
            ),
        ]
        for old, new in product(RETHROWS, repeat=2)
    ]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_frozen_cxx_nested_rethrow(tmp_path: Path, compiler: str) -> None:
    result = replay_nested_rethrow(tmp_path / "rethrow", compiler)
    plan = _rethrow_plan()
    assert result["pairs"] == {name: list(map(int, trace)) for name, _, *trace in plan}
    compatible = [name for name, same, *_ in plan if same == "true"]
    assert compatible == [f"{variant.name}:{variant.name}" for variant in RETHROWS]
    assert result["comparisons"] == dict.fromkeys(
        (variant.name for variant in RETHROWS),
        {"l0": "UNCONFIRMED", "l2": "NO_CHANGE", "l4_l5": "NO_CHANGE"},
    )
    (tmp_path / "nested-rethrow-summary.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
