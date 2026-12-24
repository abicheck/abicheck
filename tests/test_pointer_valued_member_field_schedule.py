# SPDX-License-Identifier: Apache-2.0
"""Certify the reduced member-pointer schedule against the full replay."""

import shutil
from pathlib import Path

import pytest

from abiforge.run.pointer_valued_member_fields import CallbackLookup, Variation, replay
from tests._callable_alias_reports import require_modern_clang
from tests._integration_platform import LINUX_ONLY
from tests._pointer_member_field_cases import REPLAYS

pytestmark = [pytest.mark.integration, LINUX_ONLY]


@pytest.mark.parametrize("backend", ["clang", "castxml"])
@pytest.mark.parametrize(("variation", "indirection", "lookup"), REPLAYS)
@pytest.mark.sparse_matrix(axes=("variation", "backend"))
def test_pointer_valued_member_field_schedule(
    tmp_path: Path,
    backend: str,
    indirection: str,
    variation: Variation,
    lookup: CallbackLookup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    require_modern_clang(tmp_path, monkeypatch)
    if backend == "castxml" and not shutil.which("castxml"):
        pytest.skip("CastXML is required")
    reduced = tmp_path / "compact"
    reduced.mkdir()
    full = replay(
        tmp_path,
        "clang++",
        "c++20",
        backend,
        indirection,
        variation=variation,
        lookup=lookup,
    )
    compact = replay(
        reduced,
        "clang++",
        "c++20",
        backend,
        indirection,
        reduced=True,
        variation=variation,
        lookup=lookup,
    )
    assert (full["compiled_releases"], full["executed_scenarios"]) == (12, 144)
    assert (compact["compiled_releases"], compact["executed_scenarios"]) == (4, 16)
    assert full["compact_rows"] == compact["compact_rows"]
