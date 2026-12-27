# SPDX-License-Identifier: Apache-2.0
"""Answers that comparing real library releases showed to be wrong.

A canary states the wrong answer of today. It fails when the gap closes; the
entry then leaves docs/contribute/known-gaps.md, and the test states the right one.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from click.testing import CliRunner

from abicheck.cli import main

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        shutil.which("castxml") is None or shutil.which("g++") is None,
        reason="needs castxml and g++",
    ),
]


def _kinds(tmp: Path, old: str, new: str, body: str) -> set[tuple[str, str]]:
    """Kind and symbol of each finding of the CastXML comparison."""
    args = ["compare"]
    for side, header in (("old", old), ("new", new)):
        root = tmp / side
        root.mkdir()
        (root / "h.hpp").write_text("#pragma once\n#include <vector>\n" + header)
        (root / "l.cpp").write_text('#include "h.hpp"\n' + body)
        subprocess.run(
            ["g++", "-shared", "-fPIC", "-o", root / "l.so", root / "l.cpp"],
            check=True,
        )
        args.append(str(root / "l.so"))
    for side in ("old", "new"):
        args += ["--header", f"{side}={tmp / side / 'h.hpp'}"]
    report = tmp / "r.json"
    env = {"ABICHECK_AST_FRONTEND": "castxml"}
    res = CliRunner().invoke(main, [*args, "-o", f"json={report}"], env=env)
    assert report.exists(), res.output
    return {(c["kind"], c["symbol"]) for c in json.loads(report.read_text())["changes"]}


@pytest.mark.known_gap_canary
def test_a_member_template_makes_its_sibling_look_inline(tmp_path: Path) -> None:
    """An inline member template added beside an exported member of that name.
    The exported member is declared as before and stays out of line."""
    free = (
        "template<class T> inline M& operator>>(M& m, std::vector<T>& x)"
        "{ x.clear(); return m; }\n"
    )
    member = (
        "template<class T> inline M& M::operator>>(std::vector<T>& x)"
        "{ x.clear(); return *this; }\n"
    )
    old = "struct M { M& operator>>(long& i); int v; };\n" + free
    new = (
        "struct M { M& operator>>(long& i);"
        " template<class T> M& operator>>(std::vector<T>& x); int v; };\n" + member
    )
    found = _kinds(
        tmp_path, old, new, "M& M::operator>>(long& i) { i = v; return *this; }\n"
    )
    assert ("func_became_inline", "_ZN1MrsERl") in found


def test_a_copy_constructor_that_works_again_is_an_added_function(
    tmp_path: Path,
) -> None:
    """The copy constructor was declared (deleted) in the same public header."""
    text = (
        "struct Lock {{ Lock() : id(3) {{}} Lock(const Lock&) = {}; int id; }};\n"
        "int owner(const Lock&);\n"
    )
    found = _kinds(
        tmp_path,
        text.format("delete"),
        text.format("default"),
        "int owner(const Lock& l) { return l.id; }\n",
    )
    kinds = {kind for kind, _ in found}
    assert "func_added" in kinds
    assert "public_reachability_changed" not in kinds
