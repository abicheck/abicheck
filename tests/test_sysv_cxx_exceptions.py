# SPDX-License-Identifier: Apache-2.0
"""Audit catch selection and unwinding through a shared library."""

from __future__ import annotations

import csv
import json
from collections.abc import Callable
from itertools import product
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from abiforge.model.sysv_cxx_exceptions import (
    ACCESS_DIAMONDS,
    ACCESS_MODES,
    CATCH_DIAMONDS,
    CATCH_MODES,
    DESTRUCTION_MODES,
    EXCEPTION_PINS,
    EXPORTED_CATCH,
    FULL_DIAMONDS,
    JOINT_DIAMONDS,
    OUTER_ACCESS_DIAMONDS,
    RANKED_ACCESS_DIAMONDS,
    RANKED_JOINT_DIAMONDS,
    RELEASED,
    RETENTIONS,
    RETHROWS,
    VARIANTS,
    Access,
    DiamondAxis,
    Retention,
    Rethrow,
    base_match,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_cxx_exception_diamond import replay_exception_diamond
from abiforge.run.sysv_cxx_exception_unload import replay_exception_unload
from abiforge.run.sysv_cxx_exceptions import (
    replay,
    replay_base_catches,
    replay_exception_destruction_thread,
    replay_exception_retention,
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
    (tmp_path / "exception-cleanup-summary.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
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
    (tmp_path / f"{mode}-summary.json").write_text(
        json.dumps(rows, indent=2) + "\n", encoding="utf-8"
    )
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


def _exception_plan(matrix: str) -> list[list[str]]:
    path = Path(__file__).parents[1] / f"formal/fixtures/sysv_cxx_{matrix}.csv"
    with path.open() as stream:
        return list(csv.reader(stream))


@pytest.mark.parametrize(
    "matrix, variants", [("rethrows", RETHROWS), ("exception_retention", RETENTIONS)]
)
def test_cxx_exception_matrix_schedule_matches_lean(
    matrix: str, variants: tuple[Rethrow | Retention, ...]
) -> None:
    plan = _exception_plan(matrix)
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
        for old, new in product(variants, repeat=2)
    ]


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.parametrize(
    "matrix, variants, runner",
    [
        ("rethrows", RETHROWS, replay_nested_rethrow),
        ("exception_retention", RETENTIONS, replay_exception_retention),
    ],
    ids=("rethrows", "exception-retention"),
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_frozen_cxx_exception_matrix(
    tmp_path: Path,
    compiler: str,
    matrix: str,
    variants: tuple[Rethrow | Retention, ...],
    runner: Callable[[Path, str], dict[str, Any]],
) -> None:
    result = runner(tmp_path / matrix, compiler)
    plan = _exception_plan(matrix)
    assert result["pairs"] == {name: list(map(int, trace)) for name, _, *trace in plan}
    compatible = {
        name for name, pair in result["pairs"].items() if pair[::2] == pair[1::2]
    }
    assert compatible == {name for name, same, *_ in plan if same == "true"}
    assert len(compatible) == len(variants)
    for variant in variants:
        comparison = result["comparisons"][variant.name]
        assert (comparison["l0"], comparison["l2"]) == ("UNCONFIRMED", "NO_CHANGE")
        revised = matrix == "rethrows" and variant.name != "original-during"
        assert comparison["l4_l5"] == (
            "COMPATIBLE_WITH_RISK" if revised else "NO_CHANGE"
        )
        assert [
            finding["kind"] for finding in comparison.get("source_diagnostics", [])
        ] == (["source_parameter_effect_changed"] if revised else [])
    receipt = "nested-rethrow" if matrix == "rethrows" else "exception-retention"
    (tmp_path / f"{receipt}-summary.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )


def test_cxx_exception_destruction_thread_schedule_matches_lean() -> None:
    plan = _exception_plan("exception_destruction_thread")
    assert plan == [
        [
            f"{old.label}:{new.label}",
            str(old.observations[0] == new.observations[0]).lower(),
            *(
                str(value)
                for pair in zip(old.observations, new.observations, strict=True)
                for value in pair
            ),
        ]
        for old, new in product(DESTRUCTION_MODES, repeat=2)
    ]
    assert sum(same == "true" for _, same, *_ in plan) == 5


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_frozen_cxx_exception_matrix_destruction_thread(
    tmp_path: Path, compiler: str
) -> None:
    result = replay_exception_destruction_thread(
        tmp_path / "destruction-thread", compiler
    )
    plan = _exception_plan("exception_destruction_thread")
    traces = result["pairs"]
    assert traces == {name: list(map(int, trace)) for name, _, *trace in plan}
    assert {name for name, (old, new, _, _) in traces.items() if old == new} == {
        name for name, same, *_ in plan if same == "true"
    }
    assert traces["worker-drop:worker-drain"] == [1, 1, 1, 2]
    assert traces["worker-drop:main-drain"] == [1, 2, 1, 3]
    assert result["comparisons"] == dict.fromkeys(
        (variant.label for variant in DESTRUCTION_MODES),
        {"l0": "UNCONFIRMED", "l2": "NO_CHANGE", "l4_l5": "NO_CHANGE"},
    )
    (tmp_path / "exception-destruction-thread-summary.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )


def test_cxx_exception_unload_schedule_matches_lean() -> None:
    plan = _exception_plan("exception_provider_unload")
    assert plan == [
        [
            f"{old.label}:{new.label}",
            str(old.observations[0] <= new.observations[0]).lower(),
            *(
                str(value)
                for pair in zip(old.observations, new.observations, strict=True)
                for value in pair
            ),
        ]
        for old, new in product(EXCEPTION_PINS, repeat=2)
    ]
    assert {name for name, same, *_ in plan if same == "false"} == {
        "keep-handle:unload",
        "nodelete:unload",
    }


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ("g++", "clang++"))
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("g++", "clang", "clang++", "readelf")),
    reason="requires glibc SysV AMD64, GCC, Clang and GNU readelf",
)
def test_frozen_cxx_exception_matrix_unload(tmp_path: Path, compiler: str) -> None:
    result = replay_exception_unload(tmp_path / "exception-unload", compiler)
    plan = _exception_plan("exception_provider_unload")
    traces = result["pairs"]
    assert traces == {name: list(map(int, trace)) for name, _, *trace in plan}
    assert {name for name, (old, new, _, _) in traces.items() if old > new} == {
        name for name, same, *_ in plan if same == "false"
    }
    assert traces["nodelete:keep-handle"] == [1, 1, 1, 1]
    assert traces["nodelete:unload"] == [1, 0, 1, 0]
    assert result["comparisons"] == dict.fromkeys(
        (variant.label for variant in EXCEPTION_PINS),
        {"l0": "UNCONFIRMED", "l2": "NO_CHANGE", "l4_l5": "NO_CHANGE"},
    )
    (tmp_path / "exception-unload-summary.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )


_DIAMOND_PLANS = {
    DiamondAxis.VIRTUALITY: ("diamond_catches", CATCH_DIAMONDS),
    DiamondAxis.ACCESS: ("diamond_access_catches", ACCESS_DIAMONDS),
    DiamondAxis.JOINT: ("diamond_joint_catches", JOINT_DIAMONDS),
    DiamondAxis.OUTER_ACCESS: ("diamond_outer_access_catches", OUTER_ACCESS_DIAMONDS),
    DiamondAxis.RANKED_ACCESS: (
        "diamond_ranked_access_catches",
        RANKED_ACCESS_DIAMONDS,
    ),
    DiamondAxis.RANKED_JOINT: ("diamond_ranked_joint_catches", RANKED_JOINT_DIAMONDS),
}


@pytest.mark.parametrize("axis", tuple(_DIAMOND_PLANS))
def test_cxx_exception_diamond_schedule_matches_lean(axis: DiamondAxis) -> None:
    fixture, layouts = _DIAMOND_PLANS[axis]
    plan = _exception_plan(fixture)
    assert plan == [
        [
            f"{old.case_name(axis)}:{new.case_name(axis)}",
            str(old.observes[0] <= new.observes[0]).lower(),
            *(
                str(int(value))
                for value in (*old.edge_values(axis), *new.edge_values(axis))
            ),
            *(str(value) for value in (*old.observes, *new.observes)),
        ]
        for old, new in product(layouts, repeat=2)
    ]
    losses = {
        DiamondAxis.JOINT: 39,
        DiamondAxis.OUTER_ACCESS: 275,
        DiamondAxis.RANKED_ACCESS: 20,
        DiamondAxis.RANKED_JOINT: 155,
    }
    assert sum(same == "false" for _, same, *_ in plan) == losses.get(axis, 3)


@pytest.mark.integration
@pytest.mark.parametrize("axis", tuple(_DIAMOND_PLANS))
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("g++", "castxml"), ("clang++", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(
        which(tool) for tool in ("g++", "clang", "clang++", "castxml", "readelf")
    ),
    reason="requires glibc SysV AMD64, GCC, Clang, CastXML and GNU readelf",
)
def test_frozen_cxx_exception_matrix_diamond(
    tmp_path: Path, compiler: str, frontend: str, axis: DiamondAxis
) -> None:
    result = replay_exception_diamond(
        tmp_path / "diamond", compiler, frontend, axis=axis
    )
    rows = result["rows"]
    fixture, layouts = _DIAMOND_PLANS[axis]
    plan = _exception_plan(fixture)
    assert set(rows) == {name for name, _, *_ in plan}
    edge_columns = 2 * len(layouts[0].edge_values(axis))
    for name, compatible, *trace in plan:
        row = rows[name]
        assert row[axis.value] == list(map(int, trace[:edge_columns]))
        assert row["native"] == list(map(int, trace[edge_columns:]))
        assert row["handler_lost"] == (compatible == "false")
    if axis == DiamondAxis.VIRTUALITY:
        assert rows["diamond-11:diamond-11"]["verdict"] == "NO_CHANGE"
        assert rows["diamond-11:diamond-01"]["handler_lost"]
        assert rows["diamond-00:diamond-01"]["verdict"] == "BREAKING"
        assert not rows["diamond-00:diamond-01"]["handler_lost"]
        receipt = "exception-diamond-summary.json"
    elif axis == DiamondAxis.ACCESS:
        assert rows["access-11:access-10"]["verdict"] == "API_BREAK"
        assert not rows["access-11:access-10"]["handler_lost"]
        assert rows["access-10:access-01"]["verdict"] == "API_BREAK"
        assert not rows["access-10:access-01"]["handler_lost"]
        assert rows["access-01:access-00"]["handler_lost"]
        receipt = "exception-diamond-access-summary.json"
    else:
        basis = _exception_plan(f"{fixture}_basis")
        assert result["live_pairs"] == [name for name, _, *_ in basis]
        assert len(basis) == (
            4 if axis in {DiamondAxis.RANKED_ACCESS, DiamondAxis.OUTER_ACCESS} else 9
        )
        assert {tuple(rows[name]["native"]) for name in result["live_pairs"]} == {
            tuple(row["native"]) for row in rows.values()
        }
        diagnostic_basis = _exception_plan(f"{fixture}_diagnostics")
        stored = result["stored_diagnostics"]
        minimum = {
            DiamondAxis.JOINT: 72,
            DiamondAxis.OUTER_ACCESS: 117,
            DiamondAxis.RANKED_ACCESS: 26,
            DiamondAxis.RANKED_JOINT: 264,
        }[axis]
        assert list(stored) == [name for name, _, *_ in diagnostic_basis]
        assert len(stored) == minimum
        for row in rows.values():
            representative = row["diagnostic_representative"]
            assert representative in stored
            assert row["native"] == rows[representative]["native"]
        assert (
            len(
                {
                    (tuple(rows[name]["native"]), json.dumps(report, sort_keys=True))
                    for name, report in stored.items()
                }
            )
            == minimum
        )
        if axis == DiamondAxis.JOINT:
            assert rows["joint-1111:joint-0011"]["handler_lost"]
            assert rows["joint-0011:joint-0110"]["verdict"] == "BREAKING"
            assert rows["joint-0011:joint-0110"]["access_findings"]
            assert rows["joint-0011:joint-0110"]["virtuality_findings"]
            assert not rows["joint-0011:joint-0110"]["handler_lost"]
        elif axis == DiamondAxis.RANKED_ACCESS:
            narrowing = rows["ranked-access-12:ranked-access-22"]
            assert narrowing["verdict"] == "API_BREAK"
            assert narrowing["ranked-access_findings"] == [
                ("Left", "protected", "private")
            ]
            assert narrowing["native"] == [0, 1, 0, 1]
            assert not narrowing["handler_lost"]
            assert rows["ranked-access-02:ranked-access-22"]["handler_lost"]
            assert rows["ranked-access-22:ranked-access-20"]["verdict"] == "NO_CHANGE"
        elif axis == DiamondAxis.RANKED_JOINT:
            loss = rows["ranked-joint-1102:ranked-joint-0022"]
            assert loss["handler_lost"]
            assert loss["verdict"] == "BREAKING"
            assert loss["access_findings"] == [("Left", "public", "private")]
            assert loss["virtuality_findings"] == [
                ("Left", "['Failure']", "[]"),
                ("Right", "['Failure']", "[]"),
            ]
            same = rows["ranked-joint-1122:ranked-joint-1122"]
            assert same["native"] == [0, 1, 0, 1]
            assert same["verdict"] == "NO_CHANGE"
        else:
            loss = rows["outer-access-0000:outer-access-2200"]
            assert loss["handler_lost"] and loss["native"] == [17, 1, 0, 1]
            assert loss["verdict"] == "API_BREAK"
            assert [finding[-1] for finding in loss["outer_findings"]] == [
                "Base class access narrowed: Raised: base Left public → private",
                "Base class access narrowed: Raised: base Right public → private",
            ]
            assert rows["outer-access-2200:outer-access-0000"]["verdict"] == "NO_CHANGE"
            assert rows["outer-access-0000:outer-access-0210"]["native"] == [
                17,
                1,
                0,
                1,
            ]
            assert rows["outer-access-0000:outer-access-0200"]["native"] == [
                17,
                1,
                17,
                1,
            ]
        receipt = f"exception-diamond-{axis.value}-summary.json"
    assert result["binary_controls"] == {
        f"control-{layouts[-1].case_name(axis)}": "UNCONFIRMED",
        layouts[0].case_name(axis): "UNCONFIRMED",
    }
    (tmp_path / receipt).write_text(json.dumps(result, indent=2) + "\n")


def test_full_cxx_diamond_schedule_matches_lean() -> None:
    axis = DiamondAxis.FULL_RUNTIME
    profiles = _exception_plan("diamond_full_runtime_profiles")
    assert len(FULL_DIAMONDS) == len(set(FULL_DIAMONDS)) == len(profiles) == 324
    assert profiles == [
        [layout.case_name(axis), *map(str, layout.observes)] for layout in FULL_DIAMONDS
    ]
    distinct = {layout.observes for layout in FULL_DIAMONDS}
    assert len(distinct) == 3
    assert {
        tuple(map(int, trace))
        for _, *trace in _exception_plan("diamond_full_runtime_basis")
    } == {(*old, *new) for old, new in product(distinct, repeat=2)}


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("g++", "castxml"), ("clang++", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(
        which(tool) for tool in ("g++", "clang", "clang++", "castxml", "readelf")
    ),
    reason="requires glibc SysV AMD64, GCC, Clang, CastXML and GNU readelf",
)
def test_frozen_cxx_exception_matrix_full_runtime(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    result = replay_exception_diamond(
        tmp_path / "diamond", compiler, frontend, axis=DiamondAxis.FULL_RUNTIME
    )
    assert result["profiles"] == {
        name: tuple(map(int, trace))
        for name, *trace in _exception_plan("diamond_full_runtime_profiles")
    }
    representative_traces = {
        name: tuple(map(int, trace))
        for name, *trace in _exception_plan("diamond_full_runtime_basis")
    }
    checks = result["runtime_representatives"]
    assert {
        name: report["native"] for name, report in checks.items()
    } == representative_traces
    assert result["transitions"] == 104976
    assert result["lost_handlers"] == 5219
    assert result["binary_controls"] == {
        "control-full-runtime-110000": "UNCONFIRMED",
        "full-runtime-110120": "UNCONFIRMED",
    }
    assert checks["full-runtime-110000:full-runtime-110000"]["verdict"] == "NO_CHANGE"
    assert checks["full-runtime-110000:full-runtime-110120"]["verdict"] == "API_BREAK"
    assert checks["full-runtime-110000:full-runtime-012001"]["verdict"] == "BREAKING"
    boundary = result["diagnostic_boundary"]
    assert boundary["pair"] == "full-runtime-110000:full-runtime-110201"
    assert boundary["native"] == (17, 1, 17, 1)
    assert boundary["verdict"] == "API_BREAK"
    assert {row["symbol"] for row in boundary["diagnostics"]} == {"Raised", "Right"}
    (tmp_path / "exception-diamond-full-runtime-summary.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
