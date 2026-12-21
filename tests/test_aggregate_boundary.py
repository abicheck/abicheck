# SPDX-License-Identifier: Apache-2.0
from __future__ import annotations

import platform
import shutil
from pathlib import Path

import pytest

from abiforge.model.aggregate_boundary import CASES, Boundary, locations
from abiforge.run.aggregate_boundary import run


def test_integer_rollback_frees_last_register_for_tail():
    assert locations(Boundary(5, False, None), False) == (6, 21, 22)
    assert locations(Boundary(5, False, None), True) == (21, 22, 6)
    assert locations(Boundary(4, True, None), True) == (21, 22, 6)
    assert locations(Boundary(6, True, None), True) == (22, 23, 24)


def test_exhaustion_in_either_bank_rolls_back_both_slots():
    assert locations(Boundary(4, False, 8), False) == (21, 5, 6)
    assert locations(Boundary(4, False, 8), True) == (21, 22, 5)
    assert locations(Boundary(6, False, 0), False) == (11, 21, 22)
    assert locations(Boundary(6, False, 0), True) == (21, 22, 23)
    with pytest.raises(ValueError, match="unsupported"):
        locations(Boundary(3, False, 0), True)


def test_split_equivalence_by_available_banks():
    assert len(set(CASES)) == 18
    for case in CASES:
        remaining = max(0, 6 - case.prefix - int(case.sret))
        # A difference needs exactly one of the two split slots in a register.
        changed = (
            remaining == 1
            if case.doubles is None
            else (remaining > 0) != (case.doubles == 0)
        )
        assert (locations(case, False) != locations(case, True)) == changed


@pytest.mark.integration
@pytest.mark.parametrize("compiler", ["gcc", "clang"])
def test_actual_register_and_stack_locations(tmp_path: Path, compiler: str):
    if (
        platform.machine() != "x86_64"
        or platform.system() != "Linux"
        or not all(shutil.which(c) for c in (compiler, "castxml", "abicheck"))
    ):
        pytest.skip("Linux x86-64 tools required")
    results = run(tmp_path / compiler, compiler, "-O0")
    assert len(results) == 18
    assert sum(r["changed"] for r in results) == 8
    assert all("func_params_changed" in r["findings"] for r in results)
