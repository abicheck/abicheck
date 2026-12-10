# SPDX-License-Identifier: Apache-2.0
"""Compiler and persisted comparison controls for specialized member imports."""

import json
import shutil
import subprocess
import sys

import pytest

from abicheck.serialization import save_snapshot
from abiforge.model.consumer_witnesses import PROJECT_CONTROLS
from abiforge.model.single_factors import HEADERS
from abiforge.run.single_factors import inspect
from abiforge.run.using_enum import build_release
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.integration
@pytest.mark.skipif(sys.platform != "linux", reason="checks unchanged ELF exports")
@pytest.mark.parametrize("backend", ("clang", "castxml"))
@pytest.mark.parametrize(
    "scenario",
    (
        "remove-enum-import-from-explicit-specialization",
        "preserve-inherited-enum-import-in-explicit-specialization",
    ),
)
def test_specialized_using_enum_respects_an_inherited_declaration(
    tmp_path, backend, scenario
):
    if shutil.which("clang++") is None or (
        backend == "castxml" and shutil.which("castxml") is None
    ):
        pytest.skip("requires the selected header frontend")
    edit = next(edit for edit in HEADERS if edit.name == scenario)
    paths = []
    for side, declarations in (("old", edit.before), ("new", edit.after)):
        header, library = build_release(
            tmp_path / side,
            "clang++",
            "-std=c++20",
            declarations + '\nextern "C" int anchor();\n',
            "",
        )
        for client, accepts in (
            (edit.client, side == "old" or edit.compatible),
            (PROJECT_CONTROLS[scenario], True),
        ):
            compiled = subprocess.run(
                ["clang++", "-std=c++20", "-fsyntax-only", "-x", "c++", "-"],
                input=f'#include "{header}"\n{client}',
                text=True,
                capture_output=True,
                timeout=30,
                check=False,
            )
            assert (compiled.returncode == 0) == accepts, compiled.stderr
        snapshot = tmp_path / f"{side}.json"
        save_snapshot(inspect(library, header, backend, ["-std=c++20"]), snapshot)
        paths.append(snapshot)
    report = tmp_path / "report.json"
    compared = subprocess.run(
        abicheck_command("compare", *paths, "-o", f"json={report}"),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert compared.returncode == (0 if edit.compatible else 2), compared.stderr
    changes = json.loads(report.read_text())["changes"]
    assert [(change["kind"], change["symbol"]) for change in changes] == (
        []
        if edit.compatible
        else [("constant_removed", "api::v1::Renderer<Mode>::active")]
    )
