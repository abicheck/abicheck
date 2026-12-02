# SPDX-License-Identifier: Apache-2.0
"""A global include preamble preserves the primary module's export evidence."""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abicheck.serialization import load_snapshot
from abiforge.model.global_module_fragment import MODULE, interface
from abiforge.run.single_factors import run
from formal.experiments.global_module_fragment import build
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(sys.platform != "linux", reason="uses ELF modules"),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("clang", "clang++", "nm")),
        reason="requires Clang and binutils",
    ),
]


@pytest.mark.parametrize("conditional", [False, True], ids=["literal", "conditional"])
def test_global_fragment_keeps_export_and_value_independent(tmp_path, conditional):
    old, before = build(
        tmp_path / "old", (True, False, 0), "c++20", "clang++", conditional=conditional
    )
    new, after = build(
        tmp_path / "new", (False, True, 3), "c++20", "clang++", conditional=conditional
    )
    alternate = None
    if not conditional:
        alternate = interface((True, True, 1)).replace(
            " # include", "#include <stddef.h>\n # include"
        )
    value_only, with_value = build(
        tmp_path / "value-only",
        (True, True, 1),
        "c++20",
        "clang++",
        source_text=alternate,
        conditional=conditional,
    )
    assert (before, after, with_value) == ((True, 3), (False, 5), (True, 5))

    def compare(a, b, *, depth="headers"):
        report = tmp_path / "report.json"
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

    removed = {
        ("func_removed", "exported", "not exported", "declaration_removed_export_kept")
    }
    assert compare(old, new) == (2, "API_BREAK", removed)
    assert compare(value_only, new) == (2, "API_BREAK", removed)
    assert compare(new, old) == (
        0,
        "COMPATIBLE",
        {("func_added", "not exported", "exported", None)},
    )
    assert compare(old, value_only) == (0, "NO_CHANGE", set())
    assert compare(old, new, depth="binary")[2] == set()
    assert load_snapshot(old).declarations.functions[0].module_export == (MODULE, True)

    source = interface((False, True, 0)).replace(
        '#include "config.hpp"', '#line 20\n#include "config.hpp"'
    )
    unknown, observed = build(
        tmp_path / "line-directive",
        (False, True, 0),
        "c++20",
        "clang++",
        source_text=source,
    )
    assert observed == (False, 5)
    assert load_snapshot(unknown).declarations.functions[0].module_export is None
    assert compare(old, unknown)[2] == set()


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
