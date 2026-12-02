"""Explicit objects change the call contract even when both pointers are ordinary."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abicheck.tu_fragment import TuFragment
from abicheck.tu_merge import merge_fragments
from abiforge.model.lambda_explicit_object import ALIAS, KINDS, POINTER_FORMS, Form
from abiforge.run.lambda_explicit_object import build
from tests._abicheck_subprocess import abicheck_command


def test_conflicting_lambda_forms_do_not_leave_a_legacy_staticness_fact() -> None:
    member = TuFragment(
        tu_name="member",
        lambda_call_kinds={ALIAS: "member"},
        lambda_call_static={ALIAS: False},
    )
    explicit = TuFragment(
        tu_name="explicit",
        lambda_call_kinds={ALIAS: "explicit_object"},
        lambda_call_static={},
    )
    merged = merge_fragments((member, explicit))
    assert merged.lambda_call_kinds is None
    assert merged.lambda_call_static is None


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_explicit_lambda_pointer_forms_survive_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontend")
    result = subprocess.run(
        [
            "clang++",
            "-std=c++23",
            "-pedantic-errors",
            "-fsyntax-only",
            "-x",
            "c++",
            "-",
        ],
        input="struct R {}; using T = decltype([](this R const&) {});\n",
        text=True,
        capture_output=True,
        timeout=15,
    )
    if result.returncode:
        pytest.skip("requires Clang with C++23 explicit object parameters")

    paths = {}
    for form in Form:
        label = KINDS[form]
        snapshot, _ = build(
            tmp_path / label, "clang++", "-std=c++23", backend, (form, True)
        )
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snapshot, paths[label])
        restored = load_snapshot(paths[label])
        assert restored.lambda_call_kinds == {
            ALIAS: label,
            "unchanged::Callback": "member",
        }
        if form is Form.EXPLICIT_OBJECT:
            assert restored.lambda_call_static == {"unchanged::Callback": False}
        if form in (Form.STATIC, Form.EXPLICIT_OBJECT):
            older = f"older-{label}"
            paths[older] = tmp_path / f"{older}.json"
            save_snapshot(replace(snapshot, lambda_call_kinds=None), paths[older])
            assert load_snapshot(paths[older]).lambda_call_kinds is None

    member, static, explicit = POINTER_FORMS
    report = tmp_path / "report.json"
    for before, after, expected in (
        ("member", "explicit_object", [(member, explicit)]),
        ("explicit_object", "member", [(explicit, member)]),
        ("static", "explicit_object", [(static, explicit)]),
        ("explicit_object", "static", [(explicit, static)]),
        ("older-static", "explicit_object", [(static, explicit)]),
        ("older-explicit_object", "static", []),
    ):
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
            and f.get("old_value") in POINTER_FORMS
            and f["symbol"] == "Callback"
            and ALIAS in f["description"]
        ] == expected
