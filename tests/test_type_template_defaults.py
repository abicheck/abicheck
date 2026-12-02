"""Qualified template-template defaults through live and stored CLI operands."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abiforge.model.config import STANDARD_BY_NAME
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from formal.experiments.type_template_defaults import build, expected_changes
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF providers"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang++", "castxml", "nm")),
        reason="requires Clang, CastXML and binutils",
    ),
]


@pytest.mark.parametrize(
    ("backend", "variable_and_concept"),
    (("clang", False), ("castxml", False), ("clang", True)),
    ids=("clang-type", "castxml-type", "clang-variable-and-concept"),
)
def test_reports_qualified_default_changes_from_live_and_stored_headers(
    tmp_path: Path, backend: str, variable_and_concept: bool
) -> None:
    std = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if std is None:
        pytest.skip("Clang has no C++26 mode")
    if variable_and_concept:
        feature = run(
            [
                "clang++",
                f"-std={std}",
                "-pedantic-errors",
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            tmp_path,
            "template<template<class> auto V, template<class> concept C> struct S;",
            check=False,
        )
        if feature.returncode:
            pytest.skip("Clang lacks variable and concept template-template parameters")
    original, changed, equivalent = (
        build(
            tmp_path / side,
            "clang++",
            f"-std={std}",
            backend,
            state,
            variable_and_concept=variable_and_concept,
        )
        for side, state in (
            ("original", (0, 1, 0)),
            ("changed", (1, 0, 3)),
            ("equivalent", (0, 1, 2)),
        )
    )

    def compare(
        *args: str | Path,
    ) -> tuple[int, str, str, list[tuple[str, str, str, str]]]:
        report = tmp_path / "report.json"
        report.unlink(missing_ok=True)
        result = run(
            abicheck_command("compare", *args, "-o", f"json={report}"),
            tmp_path,
            check=False,
        )
        assert report.is_file(), result.stderr
        data = json.loads(report.read_text(encoding="utf-8"))
        findings = sorted(
            (c["kind"], c["symbol"], c["old_value"], c["new_value"])
            for c in data["changes"]
        )
        return result.returncode, data["verdict"], data["run_outcome"]["gate"], findings

    for new in (changed, equivalent):
        findings = expected_changes(
            original[1], new[1], variable_and_concept=variable_and_concept
        )
        expected = (
            (2, "API_BREAK", "potential_breaking", findings)
            if new == changed
            else (0, "NO_CHANGE", "none", [])
        )
        assert compare(original[0], new[0]) == expected
        old_dir, new_dir = original[0].parent, new[0].parent
        assert (
            compare(
                old_dir / "libprobe.so",
                new_dir / "libprobe.so",
                "--header",
                f"old={old_dir / 'api.hpp'}",
                "--header",
                f"new={new_dir / 'api.hpp'}",
                "--set",
                f"compile.frontend={backend}",
                "--set",
                "compile.std=c++26",
            )
            == expected
        )
