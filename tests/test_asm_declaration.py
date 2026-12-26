# SPDX-License-Identifier: Apache-2.0
"""Saved source comparisons retain the direct assembly observed by a caller."""

from __future__ import annotations

import json
import platform
import shutil

import pytest

from abiforge.model.asm_declaration import SUBJECT, header
from abiforge.run.single_factors import run
from formal.experiments.asm_declaration import build_release, capture, count_nops
from tests._abicheck_subprocess import abicheck_command

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        platform.system() != "Linux" or platform.machine() != "x86_64",
        reason="uses x86-64 Linux object code",
    ),
    pytest.mark.skipif(
        any(shutil.which(tool) is None for tool in ("g++", "clang", "nm", "objdump")),
        reason="requires GCC, Clang and binutils",
    ),
]


def test_direct_asm_survives_saved_compare(tmp_path):
    snapshots = {}
    for name, count, spelling in (
        ("one", 1, "ordinary"),
        ("two", 2, "ordinary"),
        ("raw", 2, "raw"),
        ("adjacent", 2, "adjacent"),
        ("macro", 2, "ordinary"),
    ):
        release = tmp_path / name
        declaration = header((count, spelling))
        if name == "macro":
            declaration = '#define PAYLOAD "nop\\n\\tnop"\n' + declaration.replace(
                r'"nop\n\tnop"', "PAYLOAD"
            )
        build_release(release, declaration, "c++20", "g++")
        assert count_nops(release, "c++20", "g++") == count
        snapshots[name] = capture(release, "c++20")

    for old, new, changed in (
        ("one", "two", True),
        ("two", "one", True),
        ("two", "raw", False),
        ("two", "adjacent", False),
        ("two", "macro", False),
    ):
        report = tmp_path / f"{old}-{new}.json"
        result = run(
            abicheck_command(
                "compare",
                snapshots[old],
                snapshots[new],
                "--depth",
                "source",
                "--contract",
                "all",
                "-o",
                f"json={report}",
            ),
            tmp_path,
            check=False,
        )
        assert result.returncode == 0, result.stderr
        data = json.loads(report.read_text())
        # A header that writes the text through a macro gains the macro.
        same = "COMPATIBLE" if new == "macro" else "NO_CHANGE"
        assert data["verdict"] == ("COMPATIBLE_WITH_RISK" if changed else same)
        expected = [("inline_body_changed", SUBJECT)] if changed else []
        if new == "macro":
            expected = [("public_macro_added", "PAYLOAD")]
        found = [(change["kind"], change["symbol"]) for change in data["changes"]]
        assert found == expected
