# SPDX-License-Identifier: Apache-2.0
"""A global include preamble preserves the primary module's export evidence."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.extract.headers.clang.module_exports import primary_interface
from abicheck.serialization import load_snapshot
from abiforge.model.global_module_fragment import MODULE, interface
from abiforge.model.pp_private_module_fragment import interface as private_interface
from abiforge.run.single_factors import run
from formal.experiments.global_module_fragment import FragmentForm, build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="uses ELF modules"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


def _compare(tmp_path, a, b, *, depth="headers"):
    report = tmp_path / "report.json"
    report.unlink(missing_ok=True)
    result = run(
        abicheck_command(
            "compare",
            a,
            b,
            "--depth",
            depth,
            "--contract",
            "public",
            "-o",
            f"json={report}",
        ),
        tmp_path,
        check=False,
    )
    assert report.is_file(), result.stderr
    data = json.loads(report.read_text())
    changes = {
        (
            row["kind"],
            row["old_value"],
            row["new_value"],
            row.get("modulation_reason"),
        )
        for row in data["changes"]
        if row["symbol"] == "entry"
    }
    return result.returncode, data["verdict"], changes


@pytest.mark.parametrize("form", [FragmentForm.LITERAL, FragmentForm.CONDITIONAL])
def test_global_fragment_keeps_export_and_value_independent(tmp_path, form):
    old, before = build(
        tmp_path / "old", (True, False, 0), "c++20", "clang++", form=form
    )
    new, after = build(
        tmp_path / "new", (False, True, 3), "c++20", "clang++", form=form
    )
    alternate = None
    if form == FragmentForm.LITERAL:
        alternate = interface((True, True, 1)).replace(
            " # include", "#if(1)\n#include<stddef.h>\n#endif\n # include"
        )
    value_only, with_value = build(
        tmp_path / "value-only",
        (True, True, 1),
        "c++20",
        "clang++",
        source_text=alternate,
        form=form,
    )
    assert (before, after, with_value) == ((True, 3), (False, 5), (True, 5))

    removed = {
        ("func_removed", "exported", "not exported", "declaration_removed_export_kept")
    }
    assert _compare(tmp_path, old, new) == (2, "API_BREAK", removed)
    assert _compare(tmp_path, value_only, new) == (2, "API_BREAK", removed)
    assert _compare(tmp_path, new, old) == (
        0,
        "COMPATIBLE",
        {("func_added", "not exported", "exported", None)},
    )
    assert _compare(tmp_path, old, value_only) == (0, "NO_CHANGE", set())
    assert _compare(tmp_path, old, new, depth="binary")[2] == set()
    assert load_snapshot(old).declarations.functions[0].module_export == (MODULE, True)

    source = interface((False, True, 0)).replace(
        '#include "config.hpp"', '#line 20\n#include "config.hpp"'
    )
    line_controlled, observed = build(
        tmp_path / "line-directive",
        (False, True, 0),
        "c++20",
        "clang++",
        source_text=source,
    )
    assert observed == (False, 5)
    assert load_snapshot(line_controlled).declarations.functions[0].module_export == (
        MODULE,
        False,
    )
    assert _compare(tmp_path, old, line_controlled) == (2, "API_BREAK", removed)

    macro_directive = source.replace(
        "#line 20", "#define SOURCE_LINE 20\n#line SOURCE_LINE"
    )
    unknown, observed = build(
        tmp_path / "macro-line-directive",
        (False, True, 0),
        "c++20",
        "clang++",
        source_text=macro_directive,
    )
    assert observed == (False, 5)
    assert load_snapshot(unknown).declarations.functions[0].module_export is None
    assert _compare(tmp_path, old, unknown)[2] == set()


def test_inactive_module_declaration_does_not_supply_the_name(tmp_path):
    source = interface((True, False, 0)).replace(
        '#include "config.hpp"',
        '#if 0\nexport module inactive.name;\n#endif\n#include "config.hpp"',
    )
    path, observed = build(
        tmp_path / "inactive", (True, False, 0), "c++20", "clang++", source_text=source
    )
    assert observed == (True, 3)
    assert load_snapshot(path).declarations.functions[0].module_export is None


def test_complete_module_keeps_private_value_and_export_independent(tmp_path):
    def release(name, state):
        return build(
            tmp_path / name,
            state,
            "c++20",
            "clang++",
            form=FragmentForm.PRIVATE,
        )

    old, before = release("old", (True, False, 1))
    value_only, updated = release("value-only", (True, True, 2))
    removed, after = release("removed", (False, True, 3))
    assert (before, updated, after) == ((True, 3), (True, 5), (False, 5))
    assert _compare(tmp_path, old, value_only) == (0, "NO_CHANGE", set())
    assert _compare(tmp_path, value_only, removed) == (
        2,
        "API_BREAK",
        {
            (
                "func_removed",
                "exported",
                "not exported",
                "declaration_removed_export_kept",
            )
        },
    )
    assert _compare(tmp_path, value_only, removed, depth="binary")[2] == set()
    for path, export in ((old, True), (value_only, True), (removed, False)):
        functions = load_snapshot(path).declarations.functions
        assert [fn.module_export for fn in functions] == [(MODULE, export)] * 2

    # A continued comment can hide an apparent primary declaration.
    source = private_interface((False, True, 0)).replace(
        "export module fixture.core;",
        "// hidden \\\nexport module inactive.name;\nexport module fixture.core;",
    )
    spliced = value_only.parent / "continued-comment.cppm"
    spliced.write_text(source, encoding="utf-8")
    preprocessed = run(
        [
            "clang++",
            "-std=c++20",
            "-pedantic-errors",
            "-Wno-comment",
            "-E",
            "-P",
            spliced,
        ],
        value_only.parent,
    )
    assert "export module fixture.core;" in preprocessed.stdout
    assert "inactive.name" not in preprocessed.stdout
    assert primary_interface(spliced) is None
