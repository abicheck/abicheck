"""Check attributed structured bindings in rendered source comparisons."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model import condition_declarations
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.structured_bindings import State, header, observation
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from formal.experiments.labels import build
from formal.experiments.structured_bindings import condition_flags
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF providers"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


@pytest.mark.parametrize("condition", (False, True), ids=("binding", "condition"))
def test_binding_attributes_preserve_source_body_evidence(
    tmp_path: Path, condition: bool
) -> None:
    standard = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if standard is None:
        pytest.skip("Clang has no C++26 mode")
    spelling = condition_declarations.header if condition else header
    flags = condition_flags(tmp_path, "clang++", standard) if condition else ()
    annotated_form = 3 if condition else 2

    def release(label: str, state: State, attribute: str = "maybe_unused") -> Path:
        return build(
            tmp_path / label,
            spelling(state, attribute=attribute),
            observation(state),
            standard,
            "clang++",
            extra_flags=flags,
        )[0]

    original = release("original", (0, 0, 0))
    annotated = release("annotated", (0, 0, annotated_form))
    selection_changed = release("selection", (1, 0, annotated_form))
    deprecated = release("deprecated", (0, 0, 2), "deprecated")
    diagnostic = run(
        [
            "clang++",
            f"-std={standard}",
            *flags,
            "-Werror=deprecated-declarations",
            "-fsyntax-only",
            "-x",
            "c++",
            "api.hpp",
        ],
        deprecated.parent,
        check=False,
    )
    assert diagnostic.returncode == 1
    name = "a" if condition else "left"
    assert f"'{name}' is deprecated" in diagnostic.stderr

    def compare(*operands: str | Path) -> tuple[str, list[tuple[str, str]]]:
        report = tmp_path / "report.json"
        run(
            abicheck_command(
                "compare",
                *operands,
                "--depth",
                "source",
                "--contract",
                "all",
                "-o",
                f"json={report}",
            ),
            tmp_path,
        )
        data = json.loads(report.read_text(encoding="utf-8"))
        return data["verdict"], [
            (change["kind"], change["symbol"]) for change in data["changes"]
        ]

    changed = "COMPATIBLE_WITH_RISK", [("inline_body_changed", "fixture::compute")]
    assert compare(original, annotated) == ("NO_CHANGE", [])
    assert compare(annotated, selection_changed) == changed
    assert compare(annotated, deprecated) == changed

    def compare_releases(before: Path, after: Path):
        operands: list[str | Path] = [before / "libprobe.so", after / "libprobe.so"]
        for side, root in (("old", before), ("new", after)):
            operands.extend(
                (
                    "--header",
                    f"{side}={root / 'api.hpp'}",
                    "--sources",
                    f"{side}={root}",
                    "--build-info",
                    f"{side}={root / 'compile_commands.json'}",
                )
            )
        return compare(
            *operands, "--set", "compile.frontend=clang", "--set", "compile.std=c++26"
        )

    assert compare_releases(original.parent, annotated.parent) == ("NO_CHANGE", [])
    assert compare_releases(annotated.parent, selection_changed.parent) == changed

    old = load_snapshot(original)
    assert old.build_source is not None and old.build_source.source_abi is not None
    old.build_source.source_abi.coverage["fact_set"]["producer_version"] = (
        "0.23" if condition else "0.22"
    )
    legacy = tmp_path / "legacy.json"
    save_snapshot(old, legacy)
    _, findings = compare(legacy, annotated)
    assert "source_fact_coverage_incomplete" in {kind for kind, _ in findings}
    assert "inline_body_changed" not in {kind for kind, _ in findings}
