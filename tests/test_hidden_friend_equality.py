"""A persisted hidden equality keeps its identity when defaulting deletes it."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.hidden_friend_equality import SYMBOL, State
from abiforge.run.hidden_friend_equality import build
from abiforge.run.single_factors import inspect, run
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_hidden_equality_deletion_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires the Linux x86-64 compiler and header frontend")

    paths = {}
    for label, state, private in (
        ("callable", State.CALLABLE, False),
        ("private", State.CALLABLE, True),
        ("deleted", State.DELETED, True),
        ("absent", State.ABSENT, False),
    ):
        snap, _ = build(
            tmp_path / label, "clang++", "-std=c++20", backend, (state, private)
        )
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snap, paths[label])

    root = tmp_path / "callable"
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
    assert SYMBOL in {line.split()[-1] for line in rows.splitlines()}
    paths["exported"] = tmp_path / "exported.json"
    save_snapshot(
        inspect(library, root / "api.hpp", backend, ["-std=c++20"]), paths["exported"]
    )

    report = tmp_path / "report.json"
    for before, after, expected, exit_code in (
        ("callable", "private", [], 0),
        ("callable", "deleted", ["func_deleted"], 2 if backend == "castxml" else 4),
        ("private", "absent", ["hidden_friend_removed", "inline_function_removed"], 2),
        ("deleted", "absent", [], 0),
        ("exported", "deleted", ["func_deleted"], 4),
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
        assert (
            sorted(
                finding["kind"] for finding in changes if finding["symbol"] == SYMBOL
            )
            == expected
        )
