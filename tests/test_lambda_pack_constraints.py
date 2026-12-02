"""Compare pack folds on the named lambda after extracting and loading snapshots."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.lambda_constraints import ALIAS, KEY, OTHER_KEY, SIBLING_KEY
from abiforge.model.lambda_pack_constraints import (
    BINARY_FOLD,
    MACRO_FOLD,
    NAMED_TYPE_CONSTRAINT,
    header,
)
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_explicit_object_lambda_pack_constraints_survive_saved_compare(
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
    encoded = {}
    for label, source in (
        ("none", header((0, False))),
        ("and", "// Élément\n" + header((1, False))),
        ("or", header((2, True))),
        (
            "both",
            header((3, True))
            + "\nusing Address = decltype(&api::Callback::operator()<api::Neither, api::OnlyA>);\n",
        ),
        ("named", NAMED_TYPE_CONSTRAINT),
        ("left", header((2, False), left=True)),
        ("macro", MACRO_FOLD),
        ("binary", BINARY_FOLD),
    ):
        api, library = build_release(tmp_path / label, "clang++", "-std=c++23", source)
        snapshot = inspect(library, api, backend, ["-std=c++23"])
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])
        stored = load_snapshot(paths[label]).cxx_concept_constraints
        assert stored is not None and stored == snapshot.cxx_concept_constraints
        expected_keys = {SIBLING_KEY, OTHER_KEY}
        if label not in {"macro", "binary"}:
            expected_keys.add(KEY)
            encoded[label] = stored[KEY]
        assert {key for key in stored if key.startswith("lambda ")} == expected_keys
        assert stored[OTHER_KEY] == "conj:"
        if label == "or":
            assert stored[KEY] == stored[SIBLING_KEY]

    assert encoded["none"] == "conj:"
    assert encoded["and"] != encoded["or"]
    assert encoded["and"] == encoded["named"]
    assert encoded["or"] == encoded["left"]
    assert set(encoded["both"].removeprefix("conj:").split(",")) == {
        encoded["and"].removeprefix("conj:"),
        encoded["or"].removeprefix("conj:"),
    }
    for before, after, expected in (
        ("none", "and", "concept_tightened"),
        ("and", "both", "concept_tightened"),
        ("and", "or", "concept_constraint_changed"),
        ("or", "and", "concept_constraint_changed"),
        ("and", "named", None),
        ("or", "left", None),
        ("macro", "and", None),
        ("or", "binary", None),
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
            (change["kind"], change["symbol"], change["old_value"], change["new_value"])
            for change in json.loads(report.read_text())["changes"]
            if change["kind"]
            in {"concept_tightened", "concept_constraint_changed", "concept_removed"}
        ]
        assert got == (
            [(expected, ALIAS, encoded[before], encoded[after])] if expected else []
        )
