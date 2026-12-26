"""Named Unicode escapes preserve the compiler's template-default identity."""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

from abicheck.extract.headers.clang.template_default_spelling import (
    _qualified_template_name,
)
from abicheck.extract.headers.source_identifiers import identifier_tokens
from abicheck.serialization import load_snapshot, save_snapshot
from abiforge.model.named_unicode import header
from abiforge.run.lambda_static import build_release
from abiforge.run.single_factors import inspect
from tests._abicheck_subprocess import abicheck_command


@pytest.mark.parametrize(
    ("source", "expected"),
    (
        (r"api::\N{GREEK SMALL LETTER ALPHA}", "api::α"),
        (r"::api::\u{3b2}", "::api::β"),
        (r"\U000003B1::\u03B2", "α::β"),
        (r"api::\N{UNKNOWN CHARACTER}", None),
        (r"api\u003A\u003Aβ", None),
        (r"api::\U00110000", None),
        (r"api::\UFFFFFFFF", None),
        (r"api::\N{KEYCAP NUMBER SIGN}", None),
        (r"api:: β", "api::β"),
        (r"api::β eta", None),
    ),
)
def test_qualified_unicode_template_name(source: str, expected: str | None) -> None:
    assert _qualified_template_name(source) == expected


def test_identifier_scan_recovers_after_oversized_escape() -> None:
    content = rb"int \UFFFFFFFF(int); int \u03b1;"
    assert list(identifier_tokens(content)) == ["int", "int", "int", "α"]


@pytest.mark.integration
@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_unicode_template_default_survives_saved_compare(
    tmp_path: Path, backend: str
) -> None:
    tools = ("clang++", "nm", "castxml") if backend == "castxml" else ("clang++", "nm")
    if (platform.system(), platform.machine()) != ("Linux", "x86_64") or not all(
        shutil.which(tool) for tool in tools
    ):
        pytest.skip("requires Linux x86-64 and the header frontend")
    flag = "-std=c++23"
    probe = subprocess.run(
        ["clang++", flag, "-pedantic-errors", "-fsyntax-only", "-x", "c++", "-"],
        input=header((0, "named", "named")),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if probe.returncode:
        pytest.skip("requires a Clang with C++23 named universal characters")

    paths = {}
    for label, state, default in (
        ("named", (0, "named", "named"), ("api::α",)),
        ("numeric", (0, "numeric", "numeric"), ("api::α",)),
        ("direct", (0, "direct", "direct"), ("api::α",)),
        ("target", (2, "named", "named"), ("api::β",)),
        ("character", (1, "named", "named"), ("api::α",)),
        ("both", (3, "direct", "numeric"), ("api::β",)),
        ("macro", (0, "named", "direct"), None),
    ):
        source = header(state)
        if label == "macro":
            source = "#define DEFAULT_TEMPLATE api::α\n" + source.replace(
                "Target = api::α", "Target = DEFAULT_TEMPLATE"
            )
        api, library = build_release(tmp_path / label, "clang++", flag, source)
        snap = inspect(library, api, backend, [flag])
        paths[label] = tmp_path / f"{label}.json"
        save_snapshot(snap, paths[label])
        stored = load_snapshot(paths[label]).cxx_template_defaults
        assert stored is not None and stored == snap.cxx_template_defaults
        assert stored["class api::Choice"] == default

    target = ("template_param_default_changed", "api::Choice")
    marker = ("constant_changed", "api::marker")
    added = ("public_macro_added", "DEFAULT_TEMPLATE")
    for before, after, expected in (
        ("named", "numeric", set()),
        ("named", "direct", set()),
        ("named", "target", {target}),
        ("target", "named", {target}),
        ("named", "character", {marker}),
        ("named", "both", {target, marker}),
        ("named", "macro", {added}),
    ):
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
        found = {
            (c["kind"], c["symbol"]) for c in json.loads(report.read_text())["changes"]
        }
        assert found == expected
