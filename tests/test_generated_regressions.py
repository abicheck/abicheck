# SPDX-License-Identifier: Apache-2.0
"""Failures the generator found and a reviewer promoted stay fixed.

A case holds a program, its edit and what the compilers' output measures, never
an answer of abicheck's (``abiforge/run/promote_failure.py`` writes it).
"""

from __future__ import annotations

import json
import shutil
import sys

import pytest

from abiforge.run.generated_edits import SCHEMA, judge_case
from abiforge.run.promote_failure import CASES
from tests.regressions.manifest import BUG_CLASSES

PATHS = sorted(CASES.glob("*.json"))


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.stem)
def test_a_case_names_its_bug_class_and_says_what_was_measured(path):
    data = _load(path)
    assert data["schema"] == SCHEMA
    assert data["bug_class"] in {c.id for c in BUG_CLASSES}
    assert data["origin"]["failure"]["rule"]
    assert data["measured"] == sorted(set(data["measured"]))


@pytest.mark.integration
@pytest.mark.skipif(
    not (sys.platform == "linux" and shutil.which("castxml")),
    reason="needs Linux and castxml",
)
@pytest.mark.parametrize("path", PATHS, ids=lambda p: p.stem)
def test_the_report_agrees_with_the_measurements(path, tmp_path):
    data = _load(path)
    if not shutil.which(data["toolchain"]):
        pytest.skip(f"needs {data['toolchain']}")
    judged = judge_case(data["case"], tmp_path, data["toolchain"])
    assert (judged.status, judged.detail) == ("agree", "")
    assert sorted(judged.measured) == data["measured"]
