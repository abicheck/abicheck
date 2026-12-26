"""Check attributed structured bindings in rendered source comparisons."""

from __future__ import annotations

import json
import re
import shutil
import sys
from functools import partial
from pathlib import Path

import pytest

from abicheck.compare.graph_risk_names import HEADER_GRAPH_LOCATION
from abicheck.serialization import load_snapshot
from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.model import binding_packs, condition_declarations
from abiforge.model.config import STANDARD_BY_NAME
from abiforge.model.structured_bindings import State, header, observation
from abiforge.run.single_factors import run
from abiforge.run.toolchains import std_flag_for_driver
from formal.experiments.labels import build
from formal.experiments.structured_bindings import (
    condition_flags,
    supports_binding_attributes,
)
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="builds ELF providers"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


def _compare_source(
    tmp_path: Path, *operands: str | Path
) -> tuple[str, list[tuple[str, str]]]:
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


def _replayed_kinds(tmp_path: Path) -> set[str]:
    """What the last report holds beside the findings read from the headers."""
    data = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    return {
        change["kind"]
        for change in data["changes"]
        if change["source_location"] != HEADER_GRAPH_LOCATION
    }


def _compare_live(tmp_path: Path, before: Path, after: Path):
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
    return _compare_source(
        tmp_path,
        *operands,
        "--set",
        "compile.frontend=clang",
        "--set",
        "compile.std=c++26",
    )


@pytest.mark.parametrize("condition", (False, True), ids=("binding", "condition"))
def test_binding_attributes_preserve_source_body_evidence(
    tmp_path: Path, condition: bool
) -> None:
    standard = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if standard is None:
        pytest.skip("Clang has no C++26 mode")
    if not supports_binding_attributes(tmp_path, "clang++", standard):
        pytest.skip("Clang lacks C++26 structured-binding attributes")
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

    changed = "COMPATIBLE_WITH_RISK", [("inline_body_changed", "fixture::compute")]
    assert _compare_source(tmp_path, original, annotated) == ("NO_CHANGE", [])
    assert _compare_source(tmp_path, annotated, selection_changed) == changed
    assert _compare_source(tmp_path, annotated, deprecated) == changed
    assert _compare_live(tmp_path, original.parent, annotated.parent) == (
        "NO_CHANGE",
        [],
    )
    assert (
        _compare_live(tmp_path, annotated.parent, selection_changed.parent) == changed
    )

    old = load_snapshot(original)
    assert old.build_source is not None and old.build_source.source_abi is not None
    old.build_source.source_abi.coverage["fact_set"]["producer_version"] = (
        "0.23" if condition else "0.22"
    )
    legacy = tmp_path / "legacy.json"
    save_snapshot(old, legacy)
    _, findings = _compare_source(tmp_path, legacy, selection_changed)
    # The headers of both releases show the change; the older facts do not count.
    assert ("inline_body_changed", "fixture::compute") in findings
    assert _replayed_kinds(tmp_path) == {"source_fact_coverage_incomplete"}


@pytest.mark.parametrize(
    "context",
    (
        None,
        binding_packs.ControlScope.IF_CONDITION,
        binding_packs.ControlScope.SWITCH_INIT,
        binding_packs.ControlScope.RANGE_DECLARATION,
        binding_packs.CaptureMode.EMPTY,
        binding_packs.CaptureMode.VALUE_PACKS,
        binding_packs.CaptureMode.VALUE_INDEX,
        binding_packs.CaptureMode.REFERENCE_INDEX,
        binding_packs.CaptureMode.VALUE_INIT,
        binding_packs.CaptureMode.REFERENCE_INIT,
    ),
    ids=(
        "block",
        "if-condition",
        "switch-init",
        "range-declaration",
        "empty-capture",
        "value-packs",
        "value-index",
        "reference-index",
        "value-init",
        "reference-init",
    ),
)
def test_binding_pack_size_uses_keep_local_identity(
    tmp_path: Path,
    context: binding_packs.ControlScope | binding_packs.CaptureMode | None,
) -> None:
    standard = std_flag_for_driver("clang++", STANDARD_BY_NAME["c++26"])
    if standard is None:
        pytest.skip("Clang has no C++26 mode")
    macros = run(
        ["clang++", f"-std={standard}", "-dM", "-E", "-x", "c++", "-"], tmp_path, ""
    ).stdout
    feature = re.search(r"^#define __cpp_structured_bindings (\d+)L?$", macros, re.M)
    if feature is None or int(feature[1]) < 202411:
        pytest.skip("Clang lacks structured binding packs")
    if isinstance(context, binding_packs.CaptureMode):
        spelling = partial(binding_packs.capture_header, mode=context)
        if context in binding_packs.INIT_CAPTURE_MODES:
            legacy_version = "0.28"
        elif context in binding_packs.INDEX_CAPTURE_MODES:
            legacy_version = "0.27"
        else:
            legacy_version = "0.26"
    elif isinstance(context, binding_packs.ControlScope):
        spelling = partial(binding_packs.control_header, scope=context)
        legacy_version = "0.25"
    else:
        spelling = binding_packs.header
        legacy_version = "0.24"
    original, renamed, updated = (
        build(
            tmp_path / name,
            spelling(state),
            observation(state),
            standard,
            "clang++",
        )[0]
        for name, state in (
            ("original", (0, 0, 0)),
            ("renamed", (0, 0, 3)),
            ("updated", (1, 1, 3)),
        )
    )
    changed = "COMPATIBLE_WITH_RISK", [("inline_body_changed", "fixture::compute")]
    assert _compare_source(tmp_path, original, renamed) == ("NO_CHANGE", [])
    assert _compare_source(tmp_path, renamed, updated) == changed
    assert _compare_live(tmp_path, original.parent, renamed.parent) == ("NO_CHANGE", [])
    assert _compare_live(tmp_path, renamed.parent, updated.parent) == changed

    old = load_snapshot(original)
    assert old.build_source is not None and old.build_source.source_abi is not None
    old.build_source.source_abi.coverage["fact_set"]["producer_version"] = (
        legacy_version
    )
    legacy = tmp_path / "legacy-packs.json"
    save_snapshot(old, legacy)
    _, findings = _compare_source(tmp_path, legacy, updated)
    # The headers of both releases show the change; the older facts do not count.
    assert ("inline_body_changed", "fixture::compute") in findings
    assert _replayed_kinds(tmp_path) == {"source_fact_coverage_incomplete"}
