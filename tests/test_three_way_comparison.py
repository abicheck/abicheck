"""Compiler and saved-snapshot evidence for deleted three-way comparisons."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.three_way_comparison import DEFAULTED_SYMBOL, SYMBOLS
from abiforge.run.single_factors import inspect, run
from abiforge.run.three_way_comparison import build, replay
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_defaulted_three_way_deletion_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires the Linux x86-64 compiler and header frontend")

    compact = replay(tmp_path, "clang++", backend, "c++20", reduced=True)
    assert compact["reference_scenarios"] == 48
    assert compact["executed_scenarios"] == 7
    assert compact["checker_release_pairs"] == 4
    assert compact["absence_control"] == [("INLINE_FUNCTION_REMOVED", DEFAULTED_SYMBOL)]

    paths = {}
    for label, state in (
        ("callable", (True, False)),
        ("deleted", (False, False)),
        ("spelled", (True, True)),
        ("omitted", (True, False)),
    ):
        snap, _ = build(
            tmp_path / f"saved-{label}",
            "clang++",
            "-std=c++20",
            backend,
            state,
            omit_comparison=label == "omitted",
        )
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snap, paths[label])

    callable_root = tmp_path / "saved-callable"
    exported = callable_root / "libexported.so"
    run(
        [
            "clang++",
            "-std=c++20",
            "-shared",
            "-fPIC",
            "-s",
            "-x",
            "c++",
            "-",
            "-o",
            exported,
        ],
        callable_root,
        '#include "api.hpp"\nint anchor() { return (api::P{{1}} <=> api::P{{2}}) < 0; }\n',
    )
    rows = run(["nm", "-D", "--defined-only", exported], callable_root).stdout
    assert SYMBOLS <= {row.split()[-1] for row in rows.splitlines()}
    paths["exported"] = tmp_path / "exported.json"
    save_snapshot(
        inspect(exported, callable_root / "api.hpp", backend, ["-std=c++20"]),
        paths["exported"],
    )

    for before, after, expected, exit_code in (
        (
            "callable",
            "deleted",
            {("func_deleted", symbol) for symbol in SYMBOLS},
            4 if backend == "clang" else 2,
        ),
        ("deleted", "callable", set(), 0),
        ("callable", "spelled", set(), 0),
        ("callable", "omitted", {("inline_function_removed", DEFAULTED_SYMBOL)}, 2),
        ("exported", "deleted", {("func_deleted", symbol) for symbol in SYMBOLS}, 4),
    ):
        report = tmp_path / "report.json"
        result = subprocess.run(
            abicheck_command(
                "compare", paths[before], paths[after], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == exit_code, result.stderr
        changes = json.loads(report.read_text())["changes"]
        assert {
            (finding["kind"], finding["symbol"])
            for finding in changes
            if finding["symbol"] in SYMBOLS
            and finding["kind"]
            in {
                "func_deleted",
                "inline_function_removed",
                "func_return_changed",
            }
        } == expected
