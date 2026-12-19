# SPDX-License-Identifier: Apache-2.0
"""Exercise the checker trace in a process independent of pytest's coverage hooks."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from abiforge.checkers.calibration_lines import trace_checker


def test_active_trace_is_preserved(monkeypatch: pytest.MonkeyPatch) -> None:
    active = object()
    monkeypatch.setattr(sys, "gettrace", lambda: active)
    with pytest.raises(RuntimeError, match="active trace hook"), trace_checker():
        pytest.fail("a second tracer must not displace the first")


def test_line_scope_and_cleanup() -> None:
    probe = """\
import json
import sys
from abicheck.diff_types import _trailing_fam_name
from abicheck.compare.declaration_facts import is_access_narrowing
from abicheck.policy.versioning_policy import built_in_default_versioning_policy
from abiforge.checkers.calibration_lines import trace_checker

try:
    with trace_checker() as lines:
        _trailing_fam_name([])
        is_access_narrowing("private", "public")
        built_in_default_versioning_policy()
        raise ValueError("comparison failed")
except ValueError as exc:
    failure = str(exc)

clean = sys.gettrace() is None
with trace_checker() as fresh:
    _trailing_fam_name([])

def ordered(trace):
    return {key: sorted(numbers) for key, numbers in trace.items()}

print(json.dumps([failure, clean, ordered(lines), ordered(fresh), sys.gettrace() is None]))
"""
    output = subprocess.check_output(
        [sys.executable, "-S", "-c", probe],
        cwd=Path(__file__).resolve().parents[1],
        text=True,
        timeout=30,
    )
    failure, clean, lines, fresh, final = json.loads(output)
    assert failure == "comparison failed"
    assert clean and final
    assert set(lines) == {
        "abicheck/diff_types.py",
        "abicheck/compare/declaration_facts.py",
        "abicheck/policy/versioning_policy.py",
    }
    assert all(numbers and min(numbers) > 0 for numbers in lines.values())
    assert fresh == {"abicheck/diff_types.py": lines["abicheck/diff_types.py"]}
