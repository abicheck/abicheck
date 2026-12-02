"""Persist explicit lambda receiver forms through the public saved-snapshot comparison."""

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
    forms = {}
    for label, form, alternate in (
        ("concrete", Form.CONCRETE, False),
        ("forwarding", Form.FORWARDING, False),
        ("const", Form.CONST_LVALUE, False),
        ("const-named", Form.CONST_LVALUE, True),
        ("lvalue", Form.LVALUE, False),
        ("volatile", Form.VOLATILE_LVALUE, False),
        ("const-volatile", Form.CONST_VOLATILE_LVALUE, False),
        ("const-volatile-named", Form.CONST_VOLATILE_LVALUE, True),
        ("value", Form.VALUE, False),
        ("value-named", Form.VALUE, True),
        ("const-rvalue", Form.CONST_RVALUE, False),
        ("volatile-rvalue", Form.VOLATILE_RVALUE, False),
        ("const-volatile-rvalue", Form.CONST_VOLATILE_RVALUE, False),
        ("const-volatile-rvalue-named", Form.CONST_VOLATILE_RVALUE, True),
    ):
        source = header((form, alternate))
        if alternate:
            source += "\nusing Address = decltype(&api::Callback::operator()<api::Receiver>);\n"
        api, library = build_release(tmp_path / label, "clang++", "-std=c++23", source)
        snapshot = inspect(library, api, backend, ["-std=c++23"])
        paths[label] = tmp_path / f"{label}.json"
        forms[label] = DECLARATION_FORMS[form]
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

    for before, after, changed in (
        ("concrete", "const", True),
        ("const", "concrete", True),
        ("forwarding", "const", True),
        ("const-named", "forwarding", True),
        ("const", "lvalue", True),
        ("lvalue", "const", True),
        ("lvalue", "volatile", True),
        ("volatile", "lvalue", True),
        ("volatile", "const-volatile", True),
        ("const-volatile-named", "volatile", True),
        ("forwarding", "value", True),
        ("value-named", "forwarding", True),
        ("const", "const-rvalue", True),
        ("const-rvalue", "const", True),
        ("const-rvalue", "volatile-rvalue", True),
        ("volatile-rvalue", "const-rvalue", True),
        ("volatile-rvalue", "const-volatile-rvalue", True),
        ("const-volatile-rvalue-named", "volatile-rvalue", True),
        ("const", "const-named", False),
        ("const-volatile", "const-volatile-named", False),
        ("value", "value-named", False),
        ("const-volatile-rvalue", "const-volatile-rvalue-named", False),
        ("older", "forwarding", False),
    ):
        expected = [(forms[before], forms[after])] if changed else []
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
