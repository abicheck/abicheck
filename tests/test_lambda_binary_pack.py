"""Saved comparisons keep binary fold operands, operators, and initializer values."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.lambda_binary_pack import (
    header,
    literal_form_header,
    literal_header,
    value_header,
)
from abiforge.model.lambda_constraints import ALIAS, KEY, OTHER_KEY, SIBLING_KEY
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
@pytest.mark.parametrize("value_pack", (False, True), ids=("type-pack", "value-pack"))
def test_binary_lambda_pack_folds_survive_saved_compare(
    tmp_path: Path, backend: str, value_pack: bool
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

    if value_pack:
        sources = (
            ("and", "// Élément\n" + value_header((1, False))),
            (
                "and-trailing",
                value_header((1, True))
                + "\nusing Address = decltype(&api::Callback::operator()<api::Neither, true, 1>);\n",
            ),
            ("negated", value_header((3, False))),
            ("negated-trailing", value_header((3, True))),
            ("or", value_header((5, True))),
            ("zero", value_header((0, False))),
            ("or-negated", value_header((7, True))),
        )
        transitions = (
            ("and", "and-trailing", False),
            ("negated", "negated-trailing", False),
            ("and-trailing", "negated-trailing", True),
            ("and-trailing", "or", True),
            ("and-trailing", "zero", True),
            ("zero", "and-trailing", True),
            ("zero", "or-negated", True),
            ("or-negated", "zero", True),
        )
    else:
        sources = (
            ("and", "// Élément\n" + header((0, False))),
            (
                "and-trailing",
                header((0, True))
                + "\nusing Address = decltype(&api::Callback::operator()<api::Neither, true, api::OnlyA>);\n",
            ),
            ("negated", header((1, False))),
            ("or", header((2, True))),
            ("left", header((0, False), left=True)),
            ("true", literal_header("&&", True)),
            (
                "true-words-trailing",
                literal_header("&&", True).replace("&& ... &&", "and ... &&"),
            ),
            (
                "or-words-trailing",
                header((2, True)).replace("|| ... ||", "|| ... or"),
            ),
            ("false", literal_header("&&", False)),
            ("not-true", literal_form_header((3, False))),
            ("not-true-trailing", literal_form_header((3, True))),
            ("not-false", literal_form_header((2, True))),
            ("unary", literal_header("&&", None)),
        )
        transitions = (
            ("and", "and-trailing", False),
            ("and", "negated", True),
            ("and", "or", True),
            ("and", "left", True),
            ("true", "false", True),
            ("false", "true", True),
            ("true", "true-words-trailing", False),
            ("or", "or-words-trailing", False),
            ("true", "not-true", True),
            ("false", "not-true", True),
            ("not-true", "false", True),
            ("true", "not-false", True),
            ("not-true", "not-true-trailing", False),
            ("true", "unary", True),
        )
    paths = {}
    constraints = {}
    for label, source in sources:
        api, library = build_release(tmp_path / label, "clang++", "-std=c++23", source)
        snap = inspect(library, api, backend, ["-std=c++23"])
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snap, paths[label])
        stored = load_snapshot(paths[label]).cxx_concept_constraints
        assert stored is not None and stored == snap.cxx_concept_constraints
        assert {key for key in stored if key.startswith("lambda ")} == {
            KEY,
            OTHER_KEY,
            SIBLING_KEY,
        }
        assert stored[OTHER_KEY] == "conj:"
        constraints[label] = stored[KEY]
        if label == "or":
            assert stored[KEY] == stored[SIBLING_KEY]
    primary = {
        value for label, value in constraints.items() if not label.endswith("-trailing")
    }
    assert len(primary) == (5 if value_pack else 9)

    for before, after, changed in transitions:
        assert (constraints[before] != constraints[after]) == changed
        report = tmp_path / f"{before}-to-{after}.json"
        proc = subprocess.run(
            abicheck_command(
                "compare", paths[before], paths[after], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert proc.returncode in {0, 2, 4}, proc.stderr
        got = [
            (change["kind"], change["symbol"], change["old_value"], change["new_value"])
            for change in json.loads(report.read_text())["changes"]
            if change["kind"]
            in {"concept_tightened", "concept_constraint_changed", "concept_removed"}
        ]
        expected = [
            (
                "concept_constraint_changed",
                ALIAS,
                constraints[before],
                constraints[after],
            )
        ]
        assert got == (expected if changed else [])
