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
    mixed_literal_header,
    mixed_parameter_header,
    mixed_type_constraint_header,
    two_parameter_header,
    two_parameter_type_constraint_header,
    type_constraint_header,
)
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
@pytest.mark.parametrize("profile", ("one-type", "two-types", "type-and-value"))
def test_explicit_object_lambda_constraint_survives_saved_compare(
    tmp_path: Path, backend: str, profile: str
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
    if profile == "two-types":
        render = two_parameter_header
        template_arguments = "api::OnlyA, api::OnlyA"
        type_constraint = two_parameter_type_constraint_header(1, True)
        sibling_concept = "HasA"
    elif profile == "type-and-value":
        render = mixed_parameter_header
        template_arguments = "api::OnlyA, 1"
        type_constraint = mixed_type_constraint_header(False)
        sibling_concept = "Enabled"
    else:
        render = header
        template_arguments = "api::Both"
        type_constraint = type_constraint_header(1)
        sibling_concept = "HasB"
    literals = (
        (("zero", mixed_literal_header(0)), ("one", mixed_literal_header(1)))
        if profile == "type-and-value"
        else ()
    )
    for label, source in (
        ("none", render((0, False))),
        ("a", render((1, False))),
        ("b", render((2, True))),
        ("both", render((3, False))),
        (
            "both-trailing",
            render((3, True))
            + f"\nusing Address = decltype(&api::Callback::operator()<{template_arguments}>);\n",
        ),
        ("type-constraint", type_constraint),
        *literals,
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
            restored[OTHER_KEY] == "conj:"
            and f"ref:api::{sibling_concept}@" in restored[SIBLING_KEY]
        )
        constraints[label] = restored[KEY]
        if profile != "one-type" and label == "b":
            assert restored[KEY] == restored[SIBLING_KEY]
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

    assert constraints["a"] == constraints["type-constraint"]
    assert constraints["both"] == constraints["both-trailing"]
    left = constraints["a"].removeprefix("conj:")
    right = constraints["b"].removeprefix("conj:")
    assert left != right
    assert set(constraints["both"].removeprefix("conj:").split(",")) == {left, right}
    literal_transitions = ()
    if profile == "type-and-value":
        assert constraints["one"] == constraints["b"]
        assert constraints["zero"] != constraints["one"]
        literal_transitions = (
            ("zero", "one", "concept_constraint_changed"),
            ("one", "zero", "concept_constraint_changed"),
            ("b", "one", None),
        )
    for before, after, expected in (
        ("none", "a", "concept_tightened"),
        ("a", "both-trailing", "concept_tightened"),
        ("both", "a", "concept_constraint_changed"),
        ("a", "b", "concept_constraint_changed"),
        ("b", "a", "concept_constraint_changed"),
        ("a", "type-constraint", None),
        ("both", "both-trailing", None),
        ("older", "a", None),
        *literal_transitions,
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
