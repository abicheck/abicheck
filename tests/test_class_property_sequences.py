"""A CastXML annotation mentioning final preserves the customer's derivation."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.checkers.abicheck import snapshot
from abiforge.model.class_property_sequences import class_client, header
from abiforge.run.lambda_static import build_release
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.skipif(
        sys.platform != "linux", reason="requires the ELF release builder"
    ),
    pytest.mark.integration,
    pytest.mark.skipif(
        any(shutil.which(cc) is None for cc in ("clang++", "castxml")),
        reason="clang++ and castxml are required",
    ),
]


def test_annotation_final_text_preserves_derivation(tmp_path: Path) -> None:
    releases = {}
    for label, state, accepts in (
        ("plain", (False, False, 0), True),
        ("annotated", (False, False, 3), True),
        ("sealed", (True, False, 3), False),
    ):
        api, library = build_release(
            tmp_path / label, "clang++", "-std=c++17", header(state)
        )
        consumer = subprocess.run(
            [
                "clang++",
                "-std=c++17",
                "-pedantic-errors",
                "-include",
                str(api),
                "-fsyntax-only",
                "-x",
                "c++",
                "-",
            ],
            input=class_client("final"),
            capture_output=True,
            text=True,
            check=False,
        )
        assert consumer.returncode == (0 if accepts else 1), consumer.stderr
        if not accepts:
            assert "'final' is marked 'final'" in consumer.stderr
        stored = tmp_path / f"{label}.json"
        save_snapshot(
            snapshot(
                library,
                [api],
                version=label,
                is_cxx=True,
                backend="castxml",
                gcc_options="-std=c++17",
            ),
            stored,
        )
        releases[label] = (api, library, stored)

    for new_label, baseline, verdict, expected in (
        ("annotated", "plain", "NO_CHANGE", []),
        ("sealed", "annotated", "API_BREAK", [("type_became_final", "final")]),
    ):
        old_h, old_lib, old_stored = releases[baseline]
        new_h, new_lib, new_stored = releases[new_label]
        for operands in (
            (old_stored, new_stored),
            (
                old_lib,
                new_lib,
                "--header",
                f"old={old_h}",
                "--header",
                f"new={new_h}",
                "--set",
                "compile.frontend=castxml",
                "--set",
                "compile.std=c++17",
            ),
        ):
            report = tmp_path / "report.json"
            process = subprocess.run(
                abicheck_command("compare", *operands, "-o", f"json={report}"),
                capture_output=True,
                text=True,
                check=False,
            )
            assert process.returncode == (2 if expected else 0), process.stderr
            data = json.loads(report.read_text(encoding="utf-8"))
            assert data["verdict"] == verdict
            assert [
                (change["kind"], change["symbol"]) for change in data["changes"]
            ] == expected
