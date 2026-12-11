# Copyright 2026 Nikolay Petrov
# SPDX-License-Identifier: Apache-2.0
"""ADR-098 slice 5 on a real compiled library: the hazard lint end to end.

A g++-built shared library whose public header declares records holding a
``wchar_t``, a ``long double`` and a ``std::vector`` is dumped through the
CLI, once with headers and once from DWARF alone, and audited with
``compare --no-baseline``. The oracle is what the source declares: which
public record holds which member, and that a record no public function
reaches, or one holding only safe members, stays silent.
"""

from __future__ import annotations

import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not sys.platform.startswith("linux") or platform.machine() != "x86_64",
        reason="ELF x86-64: the long double rule is x86-64 only",
    ),
    pytest.mark.skipif(shutil.which("g++") is None, reason="needs g++"),
]

_HEADER = """
#pragma once
#include <vector>
struct Opts { wchar_t name[8]; long double scale; std::vector<int> tags; };
struct Safe { wchar_t *p; int n; };
void use_opts(const Opts *);
void use_safe(const Safe *);
"""

#: Only the implementation includes this: the public headers never reach it.
_INTERNAL = "#pragma once\nstruct Hidden { wchar_t w; };\n"

_SOURCE = """
#include "api.h"
#include "internal.h"
void use_opts(const Opts *o) { (void)o; }
void use_safe(const Safe *s) { (void)s; }
Hidden hidden_instance_keeps_dwarf_but_is_not_api;
"""

_EXPECTED = {
    ("Opts", "hazard.wchar-in-layout.fshort-wchar"),
    ("Opts", "hazard.long-double-in-layout.mlong-double"),
    ("Opts", "hazard.libstdcxx-container-in-layout.glibcxx-debug"),
}


def _build(root: Path) -> tuple[Path, Path]:
    include = root / "include"
    include.mkdir()
    (include / "api.h").write_text(_HEADER, encoding="utf-8")
    (root / "internal.h").write_text(_INTERNAL, encoding="utf-8")
    src = root / "api.cpp"
    src.write_text(_SOURCE, encoding="utf-8")
    so = root / "libapi.so"
    proc = subprocess.run(
        [
            "g++",
            "-g",
            "-shared",
            "-fPIC",
            "-I",
            str(include),
            "-I",
            str(root),
            "-o",
            str(so),
            str(src),
        ],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, f"g++ failed: {proc.stderr}"
    return so, include


def _audit(tmp_path: Path, so: Path, *dump_args: str) -> dict:
    snap = tmp_path / "snap.json"
    dumped = CliRunner().invoke(main, ["dump", str(so), "-o", str(snap), *dump_args])
    assert dumped.exit_code == 0, dumped.output
    out = tmp_path / "audit.json"
    res = CliRunner().invoke(
        main, ["compare", "--no-baseline", str(snap), "-o", f"json={out}"]
    )
    assert res.exit_code == 0, res.output
    return json.loads(out.read_text(encoding="utf-8"))


def _hazards(doc: dict) -> set[tuple[str, str]]:
    return {
        (f["symbol"], f["observed_value"])
        for f in doc["findings"]
        if f["kind"] == "build_config_layout_hazard"
    }


@pytest.mark.skipif(shutil.which("castxml") is None, reason="needs castxml")
def test_header_evidence_reports_exactly_the_public_hazards(tmp_path):
    so, include = _build(tmp_path)
    doc = _audit(tmp_path, so, "-H", str(include / "api.h"))
    assert _hazards(doc) == _EXPECTED
    hazards = [f for f in doc["findings"] if f["kind"] == "build_config_layout_hazard"]
    assert all(f["verdict"] == "COMPATIBLE_WITH_RISK" for f in hazards)
    assert {f["kind"] for f in hazards} == {"build_config_layout_hazard"}


def test_dwarf_evidence_names_the_fundamental_member_hazards(tmp_path):
    """{B,D}: DWARF alone carries the member types. Without headers the public
    surface does not resolve, so this cell does not assert the Hidden
    exclusion. The container rule needs headers: DWARF spells the member
    ``vector<int, std::allocator<int> >`` without its scope, and the resolver
    does not guess a template from its leaf (ADR-098 slice 5 limits)."""
    so, _ = _build(tmp_path)
    found = _hazards(_audit(tmp_path, so))
    assert {
        ("Opts", "hazard.wchar-in-layout.fshort-wchar"),
        ("Opts", "hazard.long-double-in-layout.mlong-double"),
    } <= found
    assert "Safe" not in {sym for sym, _ in found}
