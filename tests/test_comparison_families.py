"""Persist independent comparison transitions across equality declaration origins."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.comparison_families import (
    HIDDEN_FRIEND_SYMBOLS,
    MEMBER_SYMBOLS,
    SUBOBJECT_SYMBOLS,
)
from abiforge.run.comparison_families import build
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
@pytest.mark.parametrize(
    "hidden_friends", (False, True), ids=("members", "hidden-friends")
)
def test_comparison_origins_survive_saved_compare(
    tmp_path: Path, backend: str, hidden_friends: bool
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires the Linux x86-64 compiler and header frontend")

    paths = {}
    for label, state, explicit, manual_ordering in (
        ("both", (True, True), False, False),
        ("ordering", (True, False), False, False),
        ("equality", (False, True), False, False),
        ("explicit", (True, True), True, False),
        ("explicit-deleted", (True, False), True, False),
        ("manual-with", (True, True), True, True),
        ("manual-without", (True, True), False, True),
    ):
        snapshot, _ = build(
            tmp_path / label,
            "clang++",
            "-std=c++20",
            backend,
            state,
            explicit_equality=explicit,
            manual_ordering=manual_ordering,
            hidden_friends=hidden_friends,
        )
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])

    root = tmp_path / "both"
    symbols = HIDDEN_FRIEND_SYMBOLS if hidden_friends else MEMBER_SYMBOLS
    for index, operator in ((0, "<"), (1, "==")):
        label = f"exported-{index}"
        library = root / f"lib{label}.so"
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
                library,
            ],
            root,
            '#include "api.hpp"\n'
            f"int anchor() {{ return api::P{{{{1}}}} {operator} api::P{{{{2}}}}; }}\n",
        )
        rows = run(["nm", "-D", "--defined-only", library], root).stdout
        assert {symbols[index], SUBOBJECT_SYMBOLS[index]} <= {
            row.split()[-1] for row in rows.splitlines()
        }
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(
            inspect(library, root / "api.hpp", backend, ["-std=c++20"]), paths[label]
        )

    report = tmp_path / "report.json"
    source_break = 2 if backend == "castxml" else 4
    lost_order = {
        ("func_deleted", symbol) for symbol in (symbols[0], SUBOBJECT_SYMBOLS[0])
    }
    lost_equality = {
        ("func_deleted", symbol) for symbol in (symbols[1], SUBOBJECT_SYMBOLS[1])
    }
    removal = {("inline_function_removed", symbols[1])}
    if hidden_friends:
        removal.add(("hidden_friend_removed", symbols[1]))
    for before, after, expected, exit_code in (
        ("ordering", "equality", lost_order, source_break),
        ("equality", "ordering", lost_equality, source_break),
        ("both", "explicit", set(), 0),
        ("explicit", "both", set(), 0),
        ("explicit", "explicit-deleted", lost_equality, source_break),
        ("both", "explicit-deleted", lost_equality, source_break),
        ("explicit", "ordering", lost_equality, source_break),
        ("explicit-deleted", "ordering", set(), 0),
        ("ordering", "explicit", set(), 0),
        ("manual-with", "manual-without", removal, 2),
        ("exported-0", "equality", lost_order, 4),
        ("exported-1", "ordering", lost_equality, 4),
        ("exported-1", "explicit-deleted", lost_equality, 4),
    ):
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
            if finding["symbol"] in (*symbols, *SUBOBJECT_SYMBOLS)
        } == expected
