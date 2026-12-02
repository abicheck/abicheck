"""Top-level cv in a value receiver must not hide real receiver form changes."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.lambda_const_object import DECLARATION_FORMS, KINDS, Form
from abiforge.model.lambda_deduced_object import ALIAS
from abiforge.model.lambda_value_cv import forwarding_header, header as value_header
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_by_value_lambda_cv_survives_saved_compare(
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
        input="using T = decltype([](this const auto) {});\n",
        text=True,
        capture_output=True,
        timeout=15,
    )
    if probe.returncode:
        pytest.skip("requires Clang with C++23 explicit object parameters")

    paths = {}
    for label, form, source in (
        ("forwarding", Form.FORWARDING, forwarding_header()),
        ("plain", Form.VALUE, value_header((0, False))),
        ("const", Form.VALUE, value_header((1, False))),
        ("volatile", Form.VALUE, value_header((2, True))),
        (
            "const-volatile",
            Form.VALUE,
            value_header((3, True))
            + "\nusing Address = decltype(&api::Callback::operator()<api::Receiver>);\n",
        ),
    ):
        api, library = build_release(tmp_path / label, "clang++", "-std=c++23", source)
        observed = inspect(library, api, backend, ["-std=c++23"])
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(observed, paths[label])
        restored = load_snapshot(paths[label])
        assert restored.lambda_call_kinds == {
            ALIAS: KINDS[form],
            "unchanged::Callback": "member",
        }

    forward, value = DECLARATION_FORMS[Form.FORWARDING], DECLARATION_FORMS[Form.VALUE]
    for before, after, expected in (
        ("plain", "const", []),
        ("volatile", "const-volatile", []),
        ("forwarding", "const", [(forward, value)]),
        ("const-volatile", "forwarding", [(value, forward)]),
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
        assert [
            (finding["old_value"], finding["new_value"])
            for finding in json.loads(report.read_text())["changes"]
            if finding["kind"] == "typedef_base_changed"
            and finding["symbol"] == "Callback"
            and ALIAS in finding["description"]
            and (
                finding.get("old_value") in DECLARATION_FORMS
                or finding.get("new_value") in DECLARATION_FORMS
            )
        ] == expected
