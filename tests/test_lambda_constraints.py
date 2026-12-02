"""Associate a primary call template's constraints with the saved closure alias."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.lambda_constraints import (
    ALIAS,
    KEY,
    OTHER_KEY,
    SIBLING_KEY,
    header,
    type_constraint_header,
)
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_explicit_object_lambda_constraint_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontend")
    probe = subprocess.run(
        [
            "clang++",
            "-std=c++23",
            "-pedantic-errors",
            "-fsyntax-only",
            "-x",
            "c++",
            "-",
        ],
        input="using T = decltype([](this auto&&) {});\n",
        text=True,
        capture_output=True,
        timeout=15,
    )
    if probe.returncode:
        pytest.skip("requires Clang with C++23 explicit object parameters")

    paths = {}
    constraints = {}
    for label, source in (
        ("none", header((0, False))),
        ("a", header((1, False))),
        ("b", header((2, True))),
        ("both", header((3, False))),
        (
            "both-trailing",
            header((3, True))
            + "\nusing Address = decltype(&api::Callback::operator()<api::Both>);\n",
        ),
        ("placeholder", type_constraint_header(1)),
    ):
        api, library = build_release(tmp_path / label, "clang++", "-std=c++23", source)
        snapshot = inspect(library, api, backend, ["-std=c++23"])
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])
        restored = load_snapshot(paths[label]).cxx_concept_constraints
        assert restored is not None and restored == snapshot.cxx_concept_constraints
        assert {key for key in restored if key.startswith("lambda ")} == {
            KEY,
            OTHER_KEY,
            SIBLING_KEY,
        }
        assert not any("(anonymous)::operator()" in key for key in restored)
        assert (
            restored[OTHER_KEY] == "conj:" and "ref:api::HasB@" in restored[SIBLING_KEY]
        )
        constraints[label] = restored[KEY]
        if label == "none":
            assert restored[KEY] == "conj:"
            paths["older"] = tmp_path / "older.json"
            save_snapshot(
                replace(
                    snapshot,
                    cxx_concept_constraints={
                        key: v for key, v in restored.items() if key != KEY
                    },
                ),
                paths["older"],
            )

    assert constraints["a"] == constraints["placeholder"]
    assert constraints["both"] == constraints["both-trailing"]
    for before, after, expected in (
        ("none", "a", "concept_tightened"),
        ("a", "both-trailing", "concept_tightened"),
        ("both", "a", "concept_constraint_changed"),
        ("a", "b", "concept_constraint_changed"),
        ("a", "placeholder", None),
        ("both", "both-trailing", None),
        ("older", "a", None),
    ):
        report = tmp_path / f"{before}-to-{after}.json"
        proc = subprocess.run(
            abicheck_command(
                "compare", paths[before], paths[after], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode in (
            {2, 4} if expected == "concept_tightened" else {0, 2, 4}
        ), proc.stderr
        got = [
            (item["kind"], item["symbol"], item["old_value"], item["new_value"])
            for item in json.loads(report.read_text())["changes"]
            if item["kind"]
            in {"concept_constraint_changed", "concept_tightened", "concept_removed"}
        ]
        assert got == (
            [(expected, ALIAS, constraints[before], constraints[after])]
            if expected
            else []
        )
