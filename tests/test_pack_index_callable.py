"""Check binding of whole callable pointers selected by C++26 pack indexing."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from abicheck.storage.snapshot_codec import save_snapshot
from abiforge.run.pack_index_callable import CONTROLS, PROFILES, compile_release, replay
from abiforge.run.single_factors import run
from tests._abicheck_subprocess import abicheck_command
from tests._callable_alias_reports import require_pack_index_standard

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_pack_index_callable_schedule(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    require_pack_index_standard(tmp_path, backend, monkeypatch)
    reference = replay(tmp_path, "clang++", backend)
    compact_root = tmp_path / "compact"
    compact_root.mkdir()
    compact = replay(compact_root, "clang++", backend, reduced=True)
    assert reference["executed_scenarios"] == 64
    assert compact["executed_scenarios"] == 16
    assert compact["compact_rows"] == reference["compact_rows"]


@pytest.mark.parametrize("backend", ("clang", "castxml"))
def test_pack_index_callable_reported_types_compile(
    tmp_path: Path, backend: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    standard = require_pack_index_standard(tmp_path, backend, monkeypatch)
    flag = f"-std={standard}"
    releases = [tmp_path / side for side in ("before", "after", "same")]
    saved = [release / "snapshot.json" for release in releases]
    for root, snapshot_path, (index, spelling) in zip(
        releases, saved, ((0, 0), (1, 0), (0, 1)), strict=True
    ):
        save_snapshot(
            compile_release(root, "clang++", flag, backend, index, spelling),
            snapshot_path,
        )

    expected_names = PROFILES.keys() | CONTROLS
    for other, alias_changed in ((1, True), (2, False)):
        original, replacement = releases[0], releases[other]
        live = [
            original / "libprobe.so",
            replacement / "libprobe.so",
            "-H",
            f"old={original / 'api.hpp'}",
            "-H",
            f"new={replacement / 'api.hpp'}",
            "--set",
            f"compile.frontend={backend}",
            "--set",
            f"compile.std={standard}",
            *(("--set", "compile.compiler=clang++") if backend == "castxml" else ()),
        ]
        for operands in (live, [saved[0], saved[other]]):
            report = tmp_path / "changes.json"
            result = subprocess.run(
                abicheck_command("compare", *operands, "-o", f"json={report}"),
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert result.returncode == (4 if alias_changed else 0), result.stderr
            changes = {
                row["symbol"]: row
                for row in json.loads(report.read_text(encoding="utf-8"))["changes"]
                if row["kind"] == "typedef_base_changed"
                and row["symbol"] in expected_names
            }
            assert changes.keys() == (PROFILES.keys() if alias_changed else set())
            if alias_changed:
                for release, value in (
                    (original, "old_value"),
                    (replacement, "new_value"),
                ):
                    client = "\n".join(
                        [
                            '#include "api.hpp"',
                            *(
                                f"static_assert(__is_same(api::{name}, {row[value]}));"
                                for name, row in changes.items()
                            ),
                        ]
                    )
                    run(
                        [
                            "clang++",
                            flag,
                            "-pedantic-errors",
                            "-fsyntax-only",
                            "-x",
                            "c++",
                            "-",
                        ],
                        release,
                        client,
                    )
