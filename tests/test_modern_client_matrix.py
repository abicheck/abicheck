"""Compiler correspondence and directed checker findings for the Lean matrix."""

import platform
import shutil
from collections import Counter

import pytest

from abiforge.model.single_factor_modern import MODERN_HEADERS
from formal.experiments.modern_client_matrix import replay


@pytest.mark.integration
@pytest.mark.parametrize("backend", ["castxml", "clang"])
def test_certified_modern_client_selection_matches_checker(tmp_path, backend):
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        pytest.skip("requires Linux x86-64")
    if missing := [
        tool for tool in ("g++", "clang++", backend) if not shutil.which(tool)
    ]:
        pytest.skip(f"requires {', '.join(missing)}")
    rows = list(replay(tmp_path, "g++", backend, reduced=True))
    assert Counter(row["rule"] for row in rows) == {
        edit.grammar: 1 if edit.compatible else 5 for edit in MODERN_HEADERS
    }
    assert {
        (row["rule"], row["old"], row["new"]) for row in rows if row["attributed"]
    } == {
        (edit.grammar, old, new)
        for edit in MODERN_HEADERS
        if not edit.compatible
        for old, new in ((0, 1), (1, 0))
    }
    assert not any(
        row["accepts_old"] and row["accepts_new"] and row["attributed"] for row in rows
    )
