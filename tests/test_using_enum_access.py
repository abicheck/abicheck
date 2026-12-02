"""Compiler and saved-snapshot evidence for direct class enumerator access."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.using_enum import MEMBERS
from abiforge.run.single_factors import inspect
from abiforge.run.using_enum import build_release
from abiforge.run.using_enum_access import build, replay
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_class_using_enum_access_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires the Linux x86-64 compiler and header frontend")

    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    compact = replay(compact_root, "clang++", backend, "c++20", reduced=True)
    assert compact["reference_scenarios"] == 32
    assert compact["executed_scenarios"] == 23
    assert compact["checker_release_pairs"] == 16

    paths = {}
    for state in ("public", "protected", "private", "absent"):
        snapshot, _ = build(tmp_path / state, "clang++", "-std=c++20", backend, state)
        paths[state] = tmp_path / f"{state}.json"
        save_snapshot(snapshot, paths[state])
        if state == "absent":
            assert snapshot.enum_using_bindings is not None
            # The namespace-only producer recorded a class as unobserved.
            snapshot.enum_using_bindings["api::Port"] = None
            paths["legacy"] = tmp_path / "legacy.json"
            save_snapshot(snapshot, paths["legacy"])

    for variant, record in (
        (
            "base",
            "struct Base { using enum status; }; struct Port : Base { int stable; };",
        ),
        (
            "final",
            "class Port final { protected: using enum status; public: int stable; };",
        ),
    ):
        header, library = build_release(
            tmp_path / variant,
            "clang++",
            "-std=c++20",
            f"namespace api {{ enum class status {{ ready = 7, busy = 11 }}; {record} }}\n"
            "namespace control { enum class status { ready = 42 }; using enum status; }\n"
            'extern "C" int anchor();\n',
            "",
        )
        snapshot = inspect(library, header, backend, ["-std=c++20"])
        paths[variant] = tmp_path / f"{variant}.json"
        save_snapshot(snapshot, paths[variant])

    for before, after, kind in (
        ("public", "protected", "constant_changed"),
        ("public", "private", "constant_changed"),
        ("protected", "private", "constant_changed"),
        ("protected", "absent", "constant_removed"),
        ("protected", "public", ""),
        ("public", "legacy", ""),
        ("public", "base", ""),
        ("public", "final", ""),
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
        if kind:
            assert result.returncode == 2, result.stderr
        elif after not in {"base", "final"}:
            assert result.returncode == 0, result.stderr
        actual = {
            (
                change["kind"],
                change["symbol"],
                change["old_value"],
                change.get("new_value"),
            )
            for change in json.loads(report.read_text())["changes"]
            if change["kind"] in {"constant_changed", "constant_removed"}
            and change["symbol"].startswith("api::Port::")
        }
        expected = (
            {
                (
                    kind,
                    f"api::Port::{name}",
                    f"{before} api::status::{name}",
                    f"{after} api::status::{name}"
                    if kind == "constant_changed"
                    else None,
                )
                for name in MEMBERS
            }
            if kind
            else set()
        )
        assert actual == expected
