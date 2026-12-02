"""Persist const lvalue lambda receivers through the public saved-snapshot comparison."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.lambda_const_object import DECLARATION_FORMS, KINDS, Form, header
from abiforge.model.lambda_deduced_object import ALIAS
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_const_object_lambda_form_survives_saved_compare(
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
        input="using T = decltype([](this const auto&) {});\n",
        text=True,
        capture_output=True,
        timeout=15,
    )
    if probe.returncode:
        pytest.skip("requires Clang with C++23 explicit object parameters")

    paths = {}
    for label, form, alternate in (
        ("concrete", Form.CONCRETE, False),
        ("forwarding", Form.FORWARDING, False),
        ("const", Form.CONST_LVALUE, False),
        ("const-named", Form.CONST_LVALUE, True),
    ):
        source = header((form, alternate))
        if label == "const-named":
            source += "\nusing Address = decltype(&api::Callback::operator()<api::Receiver>);\n"
        api, library = build_release(tmp_path / label, "clang++", "-std=c++23", source)
        snapshot = inspect(library, api, backend, ["-std=c++23"])
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])
        restored = load_snapshot(paths[label])
        assert restored.lambda_call_kinds == {
            ALIAS: KINDS[form],
            "unchanged::Callback": "member",
        }
        assert restored.lambda_call_static == {"unchanged::Callback": False}
        if label == "const":
            paths["older"] = tmp_path / "older.json"
            old = replace(snapshot, lambda_call_kinds={"unchanged::Callback": "member"})
            save_snapshot(old, paths["older"])

    concrete, forwarding, const = DECLARATION_FORMS
    for before, after, expected in (
        ("concrete", "const", [(concrete, const)]),
        ("const", "concrete", [(const, concrete)]),
        ("forwarding", "const", [(forwarding, const)]),
        ("const-named", "forwarding", [(const, forwarding)]),
        ("const", "const-named", []),
        ("older", "forwarding", []),
    ):
        report = tmp_path / f"{before}-to-{after}.json"
        result = subprocess.run(
            abicheck_command(
                "compare", paths[before], paths[after], "-o", f"json={report}"
            ),
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode in ({2, 4} if expected else {0, 2, 4}), result.stderr
        changes = json.loads(report.read_text())["changes"]
        assert [
            (f["old_value"], f["new_value"])
            for f in changes
            if f["kind"] == "typedef_base_changed"
            and (
                f.get("old_value") in DECLARATION_FORMS
                or f.get("new_value") in DECLARATION_FORMS
            )
            and f["symbol"] == "Callback"
            and ALIAS in f["description"]
        ] == expected
