"""Persist the independent ordering and generated equality transitions."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.comparison_families import MEMBER_SYMBOLS, SUBOBJECT_SYMBOLS
from abiforge.run.comparison_families import build
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_generated_equality_deletion_is_independent_after_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires the Linux x86-64 compiler and header frontend")

    paths = {}
    for label, state, explicit in (
        ("both", (True, True), False),
        ("ordering", (True, False), False),
        ("equality", (False, True), False),
        ("explicit", (True, True), True),
    ):
        snapshot, _ = build(
            tmp_path / label,
            "clang++",
            "-std=c++20",
            backend,
            state,
            explicit_equality=explicit,
        )
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])

    root = tmp_path / "both"
    library = root / "libexported.so"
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
        '#include "api.hpp"\nint anchor() { return api::P{{1}} == api::P{{2}}; }\n',
    )
    rows = run(["nm", "-D", "--defined-only", library], root).stdout
    assert {MEMBER_SYMBOLS[1], SUBOBJECT_SYMBOLS[1]} <= {
        row.split()[-1] for row in rows.splitlines()
    }
    paths["exported"] = tmp_path / "exported.json"
    save_snapshot(
        inspect(library, root / "api.hpp", backend, ["-std=c++20"]), paths["exported"]
    )

    report = tmp_path / "report.json"
    source_break = 2 if backend == "castxml" else 4
    for before, after, lost, exit_code in (
        ("ordering", "equality", 0, source_break),
        ("equality", "ordering", 1, source_break),
        ("both", "explicit", None, 0),
        ("explicit", "both", None, 0),
        ("exported", "ordering", 1, 4),
    ):
        expected = (
            set()
            if lost is None
            else {
                ("func_deleted", MEMBER_SYMBOLS[lost]),
                ("func_deleted", SUBOBJECT_SYMBOLS[lost]),
            }
        )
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
            if finding["symbol"] in (*MEMBER_SYMBOLS, *SUBOBJECT_SYMBOLS)
        } == expected
