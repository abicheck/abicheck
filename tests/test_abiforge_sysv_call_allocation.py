# SPDX-License-Identifier: Apache-2.0
"""Check the finite allocator state certificate with real SysV AMD64 callers."""

from __future__ import annotations

import json
from pathlib import Path
from shutil import which

import pytest

from abiforge.model.sysv_call_allocation import (
    Arg,
    State,
    allocate,
    certified_transitions,
)
from abiforge.run.c_abi_l2 import native_glibc_version
from abiforge.run.sysv_call_allocation import compare_rollback, replay


def test_sysv_call_allocation_certificate() -> None:
    transitions = certified_transitions()
    assert len(transitions) == len(set(transitions)) == 441
    assert len({state for state, _ in transitions}) == 63
    before = (Arg.INT,) * 6
    stack, state = allocate((*before, Arg.INT_FP, Arg.FP))
    registers, alternative = allocate((*before, Arg.FP_FP, Arg.FP))
    assert stack[-2:] == (("m0", "m1"), ("x0",))
    assert registers[-2:] == (("x0", "x1"), ("x2",))
    assert state == State(6, 1, 2)
    assert alternative == State(6, 3, 0)


@pytest.mark.integration
@pytest.mark.parametrize(
    ("compiler", "frontend"), (("gcc", "castxml"), ("clang", "clang"))
)
@pytest.mark.skipif(
    not native_glibc_version()
    or not all(which(tool) for tool in ("gcc", "clang", "castxml", "readelf")),
    reason="requires SysV AMD64 glibc, GCC, Clang, CastXML and GNU readelf",
)
def test_sysv_call_allocation_replay(
    tmp_path: Path, compiler: str, frontend: str
) -> None:
    captures = [
        replay(tmp_path / standard, compiler, standard) for standard in ("c17", "c++17")
    ]
    for capture in captures:
        assert capture["transitions"] == 441
        assert capture["continuations"] == 6
    boundary = compare_rollback(tmp_path / "compare", compiler, frontend)
    assert boundary["L2"] == "BREAKING"
    assert boundary["control"] == "NO_CHANGE"
    assert boundary["frozen_exits"] == [41, 29, 41]
    (tmp_path / "sysv-call-allocation-summary.json").write_text(
        json.dumps(
            {"captures": captures, "frontend": frontend, "boundary": boundary}, indent=2
        )
        + "\n",
        encoding="utf-8",
    )
